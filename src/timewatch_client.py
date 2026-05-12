from __future__ import annotations

import logging
from datetime import date, datetime

import requests

logger = logging.getLogger("hibob_timewatch")

TIMEWATCH_RESPONSE_CODES: dict[int, str] = {
    200: "OK - request processed successfully",
    1300: "Data transmission is blocked",
    1301: "Unauthorized IP address",
    1302: "Invalid username and/or password",
    1303: "Invalid transmission date / bad date format",
    1304: "Invalid transmission time / bad time format",
    1305: "Invalid transaction code",
    1306: "Invalid employee detection type",
    1307: "Invalid employee number / employee not found",
    1308: "Invalid ID number / ID not found",
    1309: "Tag number not found",
    1310: "Employee is frozen",
    1311: "Invalid absence date / bad date format",
    1312: "Invalid absence start time / bad time format",
    1313: "Invalid absence end time / bad time format",
    1314: "Invalid absence code / code not found",
    1315: "Missing required field (e.g. Code, OvedDetection, AbsenceDate, etc.)",
    1316: "Cannot delete absence - no absence exists on this date",
    1317: "Cannot update data in a closed month",
    1318: "Cannot update data more than a year ahead",
    1319: "Both absence start time and end time must be provided",
    1320: "Invalid absence time range (start is after end)",
    1321: "Company does not exist",
    1322: "Cannot set partial absence for employee without work agreement",
}


class TimewatchClient:
    def __init__(self, config: dict):
        tw_cfg = config["timewatch"]
        self._base_url = tw_cfg["base_url"].rstrip("/")
        self._company_id = tw_cfg["company_id"]
        self._username = tw_cfg["username"]
        self._password = tw_cfg["password"]
        self._detection = tw_cfg.get("employee_detection", 1)
        self._timeout = tw_cfg.get("request_timeout", 30)
        self._session = requests.Session()

    def _build_url(self) -> str:
        return (
            f"{self._base_url}"
            f"/{self._company_id}"
            f"/{self._username}"
            f"/{self._password}"
        )

    def _send(self, params: dict) -> int:
        """Send a request to Timewatch and return the numeric response code."""
        url = self._build_url()
        resp = self._session.post(url, data=params, timeout=self._timeout)
        try:
            code = int(resp.text.strip())
        except ValueError:
            logger.error("Unexpected Timewatch response: %s", resp.text[:200])
            return -1
        return code

    def upsert_absence(
        self,
        employee_number: str,
        absence_date: date,
        absence_code: int,
    ) -> tuple[int, str]:
        """Create or update an absence entry. Returns (response_code, description)."""
        now = datetime.now()
        params = {
            "CompanyID": self._company_id,
            "UserName": self._username,
            "Password": self._password,
            "TransDate": now.strftime("%Y-%m-%d"),
            "TransTime": now.strftime("%H:%M:%S"),
            "Code": 1,
            "OvedDetection": self._detection,
            "OvedNumber": employee_number,
            "AbsenceDate": absence_date.strftime("%Y-%m-%d"),
            "AbsenceCode": absence_code,
        }

        logger.debug("Timewatch UPSERT: employee=%s date=%s code=%d",
                      employee_number, absence_date, absence_code)
        code = self._send(params)
        desc = TIMEWATCH_RESPONSE_CODES.get(code, f"Unknown response code: {code}")
        if code == 200:
            logger.info("  -> OK: employee=%s date=%s", employee_number, absence_date)
        else:
            logger.error("  -> FAIL (%d): %s | employee=%s date=%s",
                         code, desc, employee_number, absence_date)
        return code, desc

    def delete_absence(
        self,
        employee_number: str,
        absence_date: date,
        absence_code: int,
    ) -> tuple[int, str]:
        """Delete an existing absence entry. Returns (response_code, description)."""
        now = datetime.now()
        params = {
            "CompanyID": self._company_id,
            "UserName": self._username,
            "Password": self._password,
            "TransDate": now.strftime("%Y-%m-%d"),
            "TransTime": now.strftime("%H:%M:%S"),
            "Code": 2,
            "OvedDetection": self._detection,
            "OvedNumber": employee_number,
            "AbsenceDate": absence_date.strftime("%Y-%m-%d"),
            "AbsenceCode": absence_code,
        }

        logger.debug("Timewatch DELETE: employee=%s date=%s code=%d",
                      employee_number, absence_date, absence_code)
        code = self._send(params)
        desc = TIMEWATCH_RESPONSE_CODES.get(code, f"Unknown response code: {code}")
        if code == 200:
            logger.info("  -> OK: deleted employee=%s date=%s",
                         employee_number, absence_date)
        elif code == 1316:
            logger.warning("  -> SKIP: no absence to delete for employee=%s date=%s",
                           employee_number, absence_date)
        else:
            logger.error("  -> FAIL (%d): %s | employee=%s date=%s",
                         code, desc, employee_number, absence_date)
        return code, desc
