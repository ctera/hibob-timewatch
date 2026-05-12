from __future__ import annotations

import logging
from datetime import date, datetime

from .models import AbsenceRequest

logger = logging.getLogger("hibob_timewatch")


class CalendarConfig:
    """Shared calendar, test-filter, and absence-code resolution logic.

    Used by both SyncEngine (absence-only sync) and DailyPipeline
    (attendance + absence reconciliation).
    """

    def __init__(self, config: dict):
        self.absence_codes: dict[str, int] = config.get("absence_codes", {})
        self.display_name_codes: dict[str, int] = config.get("display_name_codes", {})
        self.half_day_codes: dict[int, int] = {
            int(k): int(v) for k, v in config.get("half_day_codes", {}).items()
        }
        self.sick_reason_codes: dict[int, int] = {
            int(k): int(v) for k, v in config.get("sick_reason_codes", {}).items()
        }

        cal = config.get("calendar", {})
        self.weekend_days: set[int] = set(cal.get("weekend_days", [4, 5]))
        self.holidays: set[date] = set()
        for h in cal.get("holidays", []):
            self.holidays.add(datetime.strptime(h, "%Y-%m-%d").date())

        test_filter = config.get("test_filter", {})
        if test_filter.get("enabled"):
            self.allowed_tw_ids: set[str] | None = set(
                test_filter.get("timewatch_ids", [])
            )
        else:
            self.allowed_tw_ids = None

    def log_summary(self) -> None:
        logger.info(
            "Calendar: weekends=%s, %d holidays loaded",
            sorted(self.weekend_days),
            len(self.holidays),
        )
        if self.allowed_tw_ids is not None:
            logger.info(
                "Test filter ACTIVE -- only syncing Timewatch IDs: %s",
                ", ".join(sorted(self.allowed_tw_ids)),
            )

    def is_workday(self, d: date) -> bool:
        if d.weekday() in self.weekend_days:
            return False
        return d not in self.holidays

    def is_allowed_employee(self, tw_id: str) -> bool:
        if self.allowed_tw_ids is None:
            return True
        return tw_id in self.allowed_tw_ids

    # ------------------------------------------------------------------
    # Absence code resolution
    # ------------------------------------------------------------------

    def resolve_absence_code(self, req: AbsenceRequest) -> int | None:
        if req.reason_code and req.reason_code in self.sick_reason_codes:
            return self.sick_reason_codes[req.reason_code]

        if req.policy_type and req.policy_type in self.absence_codes:
            return self.absence_codes[req.policy_type]

        display = req.policy_display_name or ""
        if display in self.display_name_codes:
            return self.display_name_codes[display]
        if display in self.absence_codes:
            return self.absence_codes[display]

        logger.warning(
            "No absence code mapping for policy_type=%r display_name=%r (request %d)",
            req.policy_type,
            req.policy_display_name,
            req.request_id,
        )
        return None

    def get_day_code(self, base_code: int, req: AbsenceRequest, d: date) -> int:
        """Return the correct Timewatch code for a specific day, accounting
        for half-day portions on the first/last day of a request."""
        is_first = d == req.start_date
        is_last = d == req.end_date

        is_half = False
        if is_first and req.start_portion not in ("all_day", ""):
            is_half = True
        if is_last and req.end_portion not in ("all_day", ""):
            is_half = True

        if is_half and base_code in self.half_day_codes:
            half_code = self.half_day_codes[base_code]
            logger.debug(
                "  Half-day on %s (portion=%s) -> code %d instead of %d",
                d,
                req.start_portion if is_first else req.end_portion,
                half_code,
                base_code,
            )
            return half_code
        return base_code
