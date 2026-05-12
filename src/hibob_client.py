from __future__ import annotations

import logging
from datetime import date, datetime

import requests

from .models import AbsenceRequest, Employee

logger = logging.getLogger("hibob_timewatch")


class HiBobClient:
    def __init__(self, config: dict):
        hibob_cfg = config["hibob"]
        self._base_url = hibob_cfg["base_url"].rstrip("/")
        self._auth = (hibob_cfg["service_id"], hibob_cfg["token"])
        self._tw_id_field = hibob_cfg["timewatch_id_field"]
        self._include_private = hibob_cfg.get("include_private", True)
        self._include_hourly = hibob_cfg.get("include_hourly", True)
        self._include_pending = hibob_cfg.get("include_pending", False)
        self._session = requests.Session()
        self._session.auth = self._auth
        self._session.headers.update({"Accept": "application/json"})

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self._base_url}{path}"
        resp = self._session.get(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _post(self, path: str, json_body: dict) -> dict:
        url = f"{self._base_url}{path}"
        resp = self._session.post(url, json=json_body, timeout=30)
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # Employee mapping
    # ------------------------------------------------------------------

    def fetch_employee_map(self) -> dict[str, Employee]:
        """Return a dict keyed by HiBob employee ID with Timewatch IDs."""
        body = {
            "fields": ["root.id", "root.fullName", "root.displayName",
                        "root.email", self._tw_id_field],
            "filters": [],
        }
        data = self._post("/people/search", body)
        employees: dict[str, Employee] = {}
        for emp in data.get("employees", []):
            hid = emp.get("id", "")
            tw_id = _extract_nested(emp, self._tw_id_field)
            name = emp.get("fullName") or emp.get("displayName")
            email = emp.get("email")
            employees[hid] = Employee(
                hibob_id=hid,
                timewatch_id=tw_id,
                display_name=name,
                email=email,
            )
        logger.info("Fetched %d employees (%d with Timewatch ID)",
                     len(employees),
                     sum(1 for e in employees.values() if e.timewatch_id))
        return employees

    # ------------------------------------------------------------------
    # Time-off requests
    # ------------------------------------------------------------------

    def fetch_whosout(self, from_date: date, to_date: date) -> list[AbsenceRequest]:
        params = {
            "from": from_date.isoformat(),
            "to": to_date.isoformat(),
            "includePrivate": str(self._include_private).lower(),
            "includeHourly": str(self._include_hourly).lower(),
            "includePending": str(self._include_pending).lower(),
            "includeWorkingRequests": "false",
        }
        data = self._get("/timeoff/whosout", params)
        requests_list = _parse_outs(data.get("outs", []))
        logger.info("Fetched %d time-off entries via whosout (%s to %s)",
                     len(requests_list), from_date, to_date)
        return requests_list

    def fetch_request_changes(
        self, since: datetime, include_pending: bool | None = None,
    ) -> list[AbsenceRequest]:
        params: dict = {
            "since": since.isoformat(),
            "includePending": str(
                include_pending if include_pending is not None
                else self._include_pending
            ).lower(),
        }
        data = self._get("/timeoff/requests/changes", params)
        results: list[AbsenceRequest] = []
        for ch in data.get("changes", []):
            results.append(AbsenceRequest(
                request_id=ch.get("requestId", 0),
                employee_id=ch.get("employeeId", ""),
                policy_type=ch.get("policyType") if ch.get("policyType") else None,
                policy_display_name=ch.get("policyTypeDisplayName"),
                start_date=_parse_date(ch["startDate"]),
                end_date=_parse_date(ch["endDate"]),
                start_portion=ch.get("startPortion", "all_day"),
                end_portion=ch.get("endPortion", "all_day"),
                status=ch.get("status", ""),
                change_type=ch.get("changeType", ""),
                total_cost=ch.get("totalCost", 0),
            ))
        logger.info("Fetched %d request changes since %s", len(results), since)
        return results

    def fetch_request_detail(
        self, employee_id: str, request_id: int,
    ) -> dict | None:
        """Fetch individual request details including reasonCode.
        Returns the full response dict, or None if 403/404."""
        url = f"{self._base_url}/timeoff/employees/{employee_id}/requests/{request_id}"
        resp = self._session.get(url, timeout=30)
        if resp.status_code == 403:
            return None
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        ct = resp.headers.get("content-type", "")
        if "json" not in ct:
            return None
        return resp.json()

    def enrich_with_reason_codes(
        self,
        reqs: list[AbsenceRequest],
        reason_code_map: dict[int, str],
    ) -> None:
        """Try to fetch reasonCode for each request that has a policy type
        with known reason codes (e.g. Sick). Updates requests in-place.
        Gracefully skips if the service user lacks permission (403)."""
        if not reason_code_map:
            return

        needs_enrichment = [
            r for r in reqs
            if r.policy_display_name in ("Sick",)
            and r.change_type not in ("Cancelled", "Deleted", "Canceled")
        ]
        if not needs_enrichment:
            return

        logger.info("Enriching %d Sick requests with reason codes...",
                     len(needs_enrichment))

        for req in needs_enrichment:
            detail = self.fetch_request_detail(req.employee_id, req.request_id)
            if detail is None:
                logger.warning(
                    "  Cannot fetch detail for request %d (403/404) "
                    "-- reason code enrichment unavailable. "
                    "Ask your HiBob admin to grant 'View time off requests' permission.",
                    req.request_id,
                )
                return  # stop trying, permission is missing for all
            rc = detail.get("reasonCode")
            if rc is not None:
                req.reason_code = int(rc)
                reason_name = reason_code_map.get(req.reason_code, "unknown")
                logger.info("  Request #%d -> reasonCode=%d (%s)",
                            req.request_id, req.reason_code, reason_name)

    def fetch_reason_codes(self, policy_type: str) -> dict[int, str]:
        """Fetch reason codes for a policy type. Returns {id: displayName}."""
        try:
            data = self._get(f"/timeoff/policy-types/{policy_type}/reason-codes")
        except Exception:
            return {}
        return {
            rc["id"]: rc["displayName"]
            for rc in data.get("reasonCodes", [])
            if "id" in rc and "displayName" in rc
        }


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _parse_date(val: str) -> date:
    return datetime.strptime(val, "%Y-%m-%d").date()


def _parse_outs(outs: list[dict]) -> list[AbsenceRequest]:
    results: list[AbsenceRequest] = []
    for o in outs:
        results.append(AbsenceRequest(
            request_id=o.get("requestId", 0),
            employee_id=o.get("employeeId", ""),
            policy_type=o.get("policyType") if o.get("policyType") else None,
            policy_display_name=o.get("policyTypeDisplayName"),
            start_date=_parse_date(o["startDate"]),
            end_date=_parse_date(o["endDate"]),
            start_portion=o.get("startPortion", "all_day"),
            end_portion=o.get("endPortion", "all_day"),
            status=o.get("status", ""),
        ))
    return results


def _extract_nested(emp: dict, dotted_field: str) -> str | None:
    """Extract a value from a nested dict using dotted field path like
    'payroll.custom.field_1770201445648'."""
    parts = dotted_field.split(".")
    node: dict | str | None = emp
    for part in parts:
        if isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    if isinstance(node, dict) and "value" in node:
        return str(node["value"])
    return str(node) if node is not None else None
