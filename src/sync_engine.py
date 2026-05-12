from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .calendar_utils import CalendarConfig
from .hibob_client import HiBobClient
from .models import (
    AbsenceRequest,
    Employee,
    SyncAction,
    SyncItem,
    SyncState,
)
from .timewatch_client import TimewatchClient

logger = logging.getLogger("hibob_timewatch")


class SyncEngine:
    def __init__(self, config: dict, dry_run: bool = False):
        self._config = config
        self._dry_run = dry_run
        self._hibob = HiBobClient(config)
        self._timewatch = TimewatchClient(config)
        self._cal = CalendarConfig(config)
        self._state_path = Path(config["sync"]["state_file"])
        self._lookback_days = config["sync"].get("lookback_days", 90)

        self._cal.log_summary()

    # ------------------------------------------------------------------
    # State persistence
    # ------------------------------------------------------------------

    def _load_state(self) -> SyncState:
        if self._state_path.exists():
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            return SyncState(
                last_sync_iso=raw.get("last_sync_iso", ""),
                synced_requests=raw.get("synced_requests", {}),
            )
        return SyncState()

    def _save_state(self, state: SyncState) -> None:
        if self._dry_run:
            return
        self._state_path.write_text(
            json.dumps(
                {"last_sync_iso": state.last_sync_iso,
                 "synced_requests": state.synced_requests},
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.debug("State saved to %s", self._state_path)

    # ------------------------------------------------------------------
    # Build sync plan
    # ------------------------------------------------------------------

    def _build_sync_items(
        self,
        requests: list[AbsenceRequest],
        employee_map: dict[str, Employee],
        state: SyncState,
    ) -> list[SyncItem]:
        items: list[SyncItem] = []

        for req in requests:
            rid = str(req.request_id)

            employee = employee_map.get(req.employee_id)
            if not employee:
                logger.warning("Employee %s not found in HiBob (request %d)",
                               req.employee_id, req.request_id)
                continue
            if not employee.timewatch_id:
                logger.warning("Employee %s has no Timewatch ID (request %d)",
                               employee.display_name or req.employee_id,
                               req.request_id)
                continue

            if not self._cal.is_allowed_employee(employee.timewatch_id):
                logger.debug("Skipping employee %s (Timewatch ID %s) -- not in test filter",
                             employee.display_name, employee.timewatch_id)
                continue

            absence_code = self._cal.resolve_absence_code(req)
            if absence_code is None:
                continue

            is_cancellation = req.change_type in ("Canceled", "Cancelled", "Deleted")
            prev_change = state.synced_requests.get(rid)

            if is_cancellation:
                if prev_change is None:
                    logger.debug("Request %d cancelled but was never synced, skip", req.request_id)
                    continue
                action = SyncAction.DELETE
            else:
                if prev_change == req.change_type:
                    logger.debug("Request %d already synced as %s, skip",
                                 req.request_id, req.change_type)
                    continue
                action = SyncAction.UPSERT

            for d in req.absence_dates():
                if not self._cal.is_workday(d):
                    logger.debug("  Skipping non-workday %s (weekend/holiday)", d)
                    continue
                day_code = self._cal.get_day_code(absence_code, req, d)
                items.append(SyncItem(
                    action=action,
                    employee=employee,
                    absence_date=d,
                    absence_code=day_code,
                    request=req,
                ))

        return items

    # ------------------------------------------------------------------
    # Execute
    # ------------------------------------------------------------------

    def run(
        self,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[SyncItem]:
        state = self._load_state()

        employee_map = self._hibob.fetch_employee_map()

        if state.last_sync_iso:
            since = datetime.fromisoformat(state.last_sync_iso)
        else:
            since = datetime.now(tz=timezone.utc) - timedelta(days=self._lookback_days)
            logger.info("First run -- looking back %d days to %s",
                         self._lookback_days, since.date())

        changes = self._hibob.fetch_request_changes(since, include_pending=False)

        if self._cal.sick_reason_codes:
            reason_code_map = self._hibob.fetch_reason_codes("Sick")
            self._hibob.enrich_with_reason_codes(changes, reason_code_map)

        if from_date or to_date:
            changes = [
                r for r in changes
                if (not from_date or r.end_date >= from_date)
                and (not to_date or r.start_date <= to_date)
            ]
            logger.info("Filtered to %d changes in date range %s .. %s",
                         len(changes), from_date, to_date)

        items = self._build_sync_items(changes, employee_map, state)

        upserts = [i for i in items if i.action == SyncAction.UPSERT]
        deletes = [i for i in items if i.action == SyncAction.DELETE]
        logger.info("Sync plan: %d upserts, %d deletes across %d requests",
                     len(upserts), len(deletes),
                     len({i.request.request_id for i in items}))

        if self._dry_run:
            logger.info("DRY RUN -- no changes will be pushed to Timewatch")
            for item in items:
                name = item.employee.display_name or item.employee.timewatch_id
                logger.info(
                    "  [DRY] %s  employee=%s  date=%s  code=%d  (request #%d, %s)",
                    item.action.value.upper(),
                    name,
                    item.absence_date,
                    item.absence_code,
                    item.request.request_id,
                    item.request.effective_policy_name,
                )
            return items

        for item in items:
            tw_id = item.employee.timewatch_id
            assert tw_id is not None

            if item.action == SyncAction.UPSERT:
                code, desc = self._timewatch.upsert_absence(
                    tw_id, item.absence_date, item.absence_code,
                )
            else:
                code, desc = self._timewatch.delete_absence(
                    tw_id, item.absence_date, item.absence_code,
                )

            item.response_code = code
            item.result = desc

            rid = str(item.request.request_id)
            if code == 200:
                if item.action == SyncAction.DELETE:
                    state.synced_requests.pop(rid, None)
                else:
                    state.synced_requests[rid] = item.request.change_type
            elif code == 1316 and item.action == SyncAction.DELETE:
                state.synced_requests.pop(rid, None)

        state.last_sync_iso = datetime.now(tz=timezone.utc).isoformat()
        self._save_state(state)

        ok = sum(1 for i in items if i.response_code == 200)
        fail = sum(1 for i in items if i.response_code and i.response_code != 200
                   and i.response_code != 1316)
        skip = sum(1 for i in items if i.response_code == 1316)
        logger.info("Sync complete: %d OK, %d failed, %d skipped (no absence to delete)",
                     ok, fail, skip)

        return items
