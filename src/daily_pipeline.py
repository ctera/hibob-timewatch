from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .calendar_utils import CalendarConfig
from .hibob_client import HiBobClient
from .models import AbsenceRequest, Employee
from .timewatch_client import TimewatchClient
from .timewatch_web_client import TimewatchWebClient

logger = logging.getLogger("hibob_timewatch")


class DailyPipeline:
    """End-of-day pipeline that fills attendance and syncs absences.

    For each workday in the processing range:
      - If HiBob shows approved time-off -> report absence via Timewatch API
      - If no time-off -> fill attendance hours via Timewatch web UI
      - If a retroactive vacation was added -> correct the record

    State is tracked per-employee, per-date in daily_state.json so we can
    detect retroactive changes and avoid duplicate work.
    """

    def __init__(self, config: dict, dry_run: bool = False):
        self._config = config
        self._dry_run = dry_run
        self._cal = CalendarConfig(config)
        self._hibob = HiBobClient(config)
        self._timewatch = TimewatchClient(config)
        self._timewatch_web: TimewatchWebClient | None = None

        daily_cfg = config.get("daily", {})
        self._default_entry = daily_cfg.get("default_entry", "09:00")
        self._default_exit = daily_cfg.get("default_exit", "17:00")
        self._entry_h, self._entry_m = _parse_time(self._default_entry)
        self._exit_h, self._exit_m = _parse_time(self._default_exit)

        self._state_path = Path(daily_cfg.get("state_file", "daily_state.json"))
        self._lookback_days = config["sync"].get("lookback_days", 90)

        self._cal.log_summary()

    # ------------------------------------------------------------------
    # Lazy web-client init (skipped in dry-run)
    # ------------------------------------------------------------------

    def _get_web_client(self) -> TimewatchWebClient:
        if self._timewatch_web is None:
            self._timewatch_web = TimewatchWebClient(self._config)
        return self._timewatch_web

    # ------------------------------------------------------------------
    # State persistence  (per-employee, per-date)
    # ------------------------------------------------------------------

    def _load_state(self) -> dict:
        if self._state_path.exists():
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        return {"last_run_iso": "", "employees": {}}

    def _save_state(self, state: dict) -> None:
        if self._dry_run:
            return
        self._state_path.write_text(
            json.dumps(state, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.debug("Daily state saved to %s", self._state_path)

    def _get_date_entry(self, state: dict, tw_id: str, d: date) -> dict | None:
        return (
            state.get("employees", {})
            .get(tw_id, {})
            .get("dates", {})
            .get(d.isoformat())
        )

    def _set_date_entry(
        self, state: dict, tw_id: str, d: date, entry: dict
    ) -> None:
        emp = state["employees"].setdefault(tw_id, {"dates": {}})
        emp["dates"][d.isoformat()] = entry

    # ------------------------------------------------------------------
    # Build the employee -> date -> time-off map from HiBob
    # ------------------------------------------------------------------

    @staticmethod
    def _build_timeoff_map(
        timeoff: list[AbsenceRequest],
        from_date: date,
        to_date: date,
    ) -> dict[str, dict[date, AbsenceRequest]]:
        """Map: HiBob employee_id -> {date -> request} for dates in range."""
        result: dict[str, dict[date, AbsenceRequest]] = {}
        for req in timeoff:
            by_date = result.setdefault(req.employee_id, {})
            for d in req.absence_dates():
                if from_date <= d <= to_date:
                    by_date[d] = req
        return result

    # ------------------------------------------------------------------
    # Per-date reconciliation actions
    # ------------------------------------------------------------------

    def _action_add_attendance(
        self, state: dict, tw_id: str, d: date
    ) -> bool:
        """Fill attendance hours for a workday with no time-off."""
        if self._dry_run:
            logger.info(
                "  [DRY] ADD attendance  %s  %s-%s",
                d, self._default_entry, self._default_exit,
            )
        else:
            ok = self._get_web_client().set_day(
                d, self._entry_h, self._entry_m, self._exit_h, self._exit_m,
            )
            if not ok:
                return False

        self._set_date_entry(state, tw_id, d, {
            "type": "attendance",
            "entry": self._default_entry,
            "exit": self._default_exit,
        })
        return True

    def _action_add_absence(
        self,
        state: dict,
        tw_id: str,
        d: date,
        day_code: int,
        req: AbsenceRequest,
    ) -> bool:
        """Report an absence to Timewatch for a time-off day."""
        if self._dry_run:
            logger.info(
                "  [DRY] ADD absence     %s  code=%d  (%s)",
                d, day_code, req.effective_policy_name,
            )
        else:
            code, _ = self._timewatch.upsert_absence(tw_id, d, day_code)
            if code != 200:
                return False

        self._set_date_entry(state, tw_id, d, {
            "type": "absence",
            "code": day_code,
            "request_id": req.request_id,
        })
        return True

    def _action_retro_attendance_to_absence(
        self,
        state: dict,
        tw_id: str,
        d: date,
        day_code: int,
        req: AbsenceRequest,
    ) -> bool:
        """Retroactive: clear previously-filled attendance, add absence."""
        logger.info(
            "  %s: RETROACTIVE -- replacing attendance with absence (code %d)",
            d, day_code,
        )
        if self._dry_run:
            logger.info(
                "  [DRY] CLEAR attendance + ADD absence  %s  code=%d", d, day_code
            )
        else:
            self._get_web_client().clear_day(d)
            code, _ = self._timewatch.upsert_absence(tw_id, d, day_code)
            if code != 200:
                return False

        self._set_date_entry(state, tw_id, d, {
            "type": "absence",
            "code": day_code,
            "request_id": req.request_id,
        })
        return True

    def _action_retro_absence_to_attendance(
        self, state: dict, tw_id: str, d: date, old_code: int
    ) -> bool:
        """Retroactive: delete previously-synced absence, fill attendance."""
        logger.info(
            "  %s: RETROACTIVE -- replacing absence (code %d) with attendance",
            d, old_code,
        )
        if self._dry_run:
            logger.info(
                "  [DRY] DELETE absence + ADD attendance  %s  %s-%s",
                d, self._default_entry, self._default_exit,
            )
        else:
            self._timewatch.delete_absence(tw_id, d, old_code)
            ok = self._get_web_client().set_day(
                d, self._entry_h, self._entry_m, self._exit_h, self._exit_m,
            )
            if not ok:
                return False

        self._set_date_entry(state, tw_id, d, {
            "type": "attendance",
            "entry": self._default_entry,
            "exit": self._default_exit,
        })
        return True

    # ------------------------------------------------------------------
    # Main run
    # ------------------------------------------------------------------

    def run(
        self,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> int:
        state = self._load_state()
        today = date.today()

        if to_date is None:
            to_date = today
        if from_date is None:
            if state["last_run_iso"]:
                from_date = datetime.fromisoformat(state["last_run_iso"]).date()
            else:
                from_date = today
                logger.info("First daily run -- processing today only (%s)", today)

        logger.info("Daily pipeline: %s to %s", from_date, to_date)

        if self._dry_run:
            logger.info("Mode: DRY RUN (no changes will be made)")

        # -- Fetch employee map and filter to allowed employees -----------
        employee_map = self._hibob.fetch_employee_map()
        targets: list[Employee] = [
            emp
            for emp in employee_map.values()
            if emp.timewatch_id and self._cal.is_allowed_employee(emp.timewatch_id)
        ]
        if not targets:
            logger.warning("No target employees found")
            return 0
        logger.info("Processing %d employee(s)", len(targets))

        # -- Fetch HiBob time-off for the date range ---------------------
        timeoff = self._hibob.fetch_whosout(from_date, to_date)
        timeoff_map = self._build_timeoff_map(timeoff, from_date, to_date)

        # -- Reconcile each employee x date ------------------------------
        actions = 0
        for emp in targets:
            tw_id = emp.timewatch_id
            assert tw_id is not None
            emp_timeoff = timeoff_map.get(emp.hibob_id, {})

            logger.info(
                "Employee %s (TW %s): %s to %s",
                emp.display_name or emp.hibob_id,
                tw_id,
                from_date,
                to_date,
            )

            current = from_date
            while current <= to_date:
                if not self._cal.is_workday(current):
                    logger.debug("  %s: skip (weekend/holiday)", current)
                    current += timedelta(days=1)
                    continue

                prev = self._get_date_entry(state, tw_id, current)
                has_timeoff = current in emp_timeoff

                if has_timeoff:
                    actions += self._reconcile_timeoff_day(
                        state, tw_id, current, emp_timeoff[current], prev,
                    )
                else:
                    actions += self._reconcile_work_day(
                        state, tw_id, current, prev,
                    )

                current += timedelta(days=1)

        # -- Save state ---------------------------------------------------
        state["last_run_iso"] = datetime.now(tz=timezone.utc).isoformat()
        self._save_state(state)

        logger.info("Daily pipeline complete: %d action(s) taken", actions)
        return actions

    # ------------------------------------------------------------------
    # Reconciliation helpers
    # ------------------------------------------------------------------

    def _reconcile_timeoff_day(
        self,
        state: dict,
        tw_id: str,
        d: date,
        req: AbsenceRequest,
        prev: dict | None,
    ) -> int:
        """Handle a day that HiBob says has time-off."""
        absence_code = self._cal.resolve_absence_code(req)
        if absence_code is None:
            logger.warning("  %s: skip (no absence code mapping)", d)
            return 0

        day_code = self._cal.get_day_code(absence_code, req, d)

        if prev and prev.get("type") == "attendance":
            self._action_retro_attendance_to_absence(
                state, tw_id, d, day_code, req,
            )
            return 1

        if prev and prev.get("type") == "absence":
            if prev.get("code") == day_code:
                logger.debug("  %s: already correct (absence code %d)", d, day_code)
                return 0
            logger.info(
                "  %s: updating absence code %d -> %d", d, prev.get("code"), day_code
            )
            if self._dry_run:
                logger.info(
                    "  [DRY] UPDATE absence  %s  code=%d", d, day_code
                )
            else:
                self._timewatch.upsert_absence(tw_id, d, day_code)
            self._set_date_entry(state, tw_id, d, {
                "type": "absence",
                "code": day_code,
                "request_id": req.request_id,
            })
            return 1

        logger.info(
            "  %s: adding absence (code %d, %s)",
            d, day_code, req.effective_policy_name,
        )
        self._action_add_absence(state, tw_id, d, day_code, req)
        return 1

    def _reconcile_work_day(
        self,
        state: dict,
        tw_id: str,
        d: date,
        prev: dict | None,
    ) -> int:
        """Handle a regular workday with no time-off."""
        if prev and prev.get("type") == "absence":
            old_code = prev.get("code", 0)
            self._action_retro_absence_to_attendance(state, tw_id, d, old_code)
            return 1

        if prev and prev.get("type") == "attendance":
            logger.debug("  %s: already filled (attendance)", d)
            return 0

        logger.info(
            "  %s: adding attendance %s-%s",
            d, self._default_entry, self._default_exit,
        )
        self._action_add_attendance(state, tw_id, d)
        return 1


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _parse_time(val: str) -> tuple[int, int]:
    """Parse 'HH:MM' -> (hour, minute)."""
    parts = val.split(":")
    return int(parts[0]), int(parts[1])
