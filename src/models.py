from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class ChangeType(str, Enum):
    CREATED = "Created"
    PENDING = "Pending"
    CANCELLED = "Cancelled"
    DELETED = "Deleted"
    UPDATED = "Updated"


class SyncAction(str, Enum):
    UPSERT = "upsert"
    DELETE = "delete"


@dataclass
class Employee:
    hibob_id: str
    timewatch_id: str | None = None
    display_name: str | None = None
    email: str | None = None


@dataclass
class AbsenceRequest:
    request_id: int
    employee_id: str
    policy_type: str | None
    policy_display_name: str | None
    start_date: date
    end_date: date
    start_portion: str = "all_day"
    end_portion: str = "all_day"
    status: str = ""
    change_type: str = ""
    total_cost: float = 0.0
    reason_code: int | None = None

    def absence_dates(self) -> list[date]:
        """Expand the request into individual calendar dates."""
        days: list[date] = []
        current = self.start_date
        while current <= self.end_date:
            days.append(current)
            current = date.fromordinal(current.toordinal() + 1)
        return days

    @property
    def effective_policy_name(self) -> str | None:
        return self.policy_type or self.policy_display_name


@dataclass
class SyncItem:
    action: SyncAction
    employee: Employee
    absence_date: date
    absence_code: int
    request: AbsenceRequest
    result: str | None = None
    response_code: int | None = None


@dataclass
class SyncState:
    last_sync_iso: str = ""
    synced_requests: dict[str, str] = field(default_factory=dict)
