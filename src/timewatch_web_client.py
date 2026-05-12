from __future__ import annotations

import logging
import re
from datetime import date

import requests

logger = logging.getLogger("hibob_timewatch")


class TimewatchWebClient:
    """Automates attendance filling via the Timewatch web UI.

    Uses the same HTTP endpoints as checkin.timewatch.co.il:
      - Login:   POST /punch/punch2.php
      - Set day: POST /punch/editwh3.php
    """

    def __init__(self, config: dict):
        web_cfg = config.get("timewatch_web", {})
        self._base_url = web_cfg.get(
            "base_url", "http://checkin.timewatch.co.il"
        ).rstrip("/")
        self._company = config["timewatch"]["company_id"]
        self._employee_number = web_cfg["employee_number"]
        self._password = web_cfg["password"]
        self._timeout = web_cfg.get("request_timeout", 30)
        self._session = requests.Session()
        self._internal_id: int | None = None
        self._logged_in = False

    def login(self) -> bool:
        """Authenticate with the Timewatch web UI. Returns True on success."""
        url = f"{self._base_url}/punch/punch2.php"
        data = {
            "comp": self._company,
            "name": self._employee_number,
            "pw": self._password,
        }
        resp = self._session.post(url, data=data, timeout=self._timeout)

        if "The login details you entered are incorrect" in resp.text:
            logger.error("Timewatch web login failed: incorrect credentials")
            return False

        match = re.search(
            r'id=["\']?ixemplee["\']?\s+value=["\']?(\d+)', resp.text
        )
        if not match:
            match = re.search(r'ixemplee.*?value="(\d+)"', resp.text)
        if not match:
            match = re.search(r'name=["\']?ixemplee["\']?[^>]*value=["\']?(\d+)', resp.text)

        if match:
            self._internal_id = int(match.group(1))
        else:
            logger.error(
                "Timewatch web login: could not extract employee ID from response"
            )
            return False

        self._logged_in = True
        logger.info(
            "Timewatch web login OK (internal employee ID: %d)", self._internal_id
        )
        return True

    def _ensure_logged_in(self) -> None:
        if not self._logged_in:
            if not self.login():
                raise RuntimeError("Timewatch web login failed")

    def set_day(
        self,
        day: date,
        entry_hour: int,
        entry_minute: int,
        exit_hour: int,
        exit_minute: int,
    ) -> bool:
        """Fill attendance hours for a specific day. Returns True on success."""
        self._ensure_logged_in()
        assert self._internal_id is not None

        date_str = f"{day.year}-{day.month}-{day.day}"
        data = {
            "e": self._internal_id,
            "tl": self._internal_id,
            "c": self._company,
            "d": date_str,
            "task0": 0,
            "taskdescr0": "",
            "what0": 1,
            "ehh0": entry_hour,
            "emm0": entry_minute,
            "xhh0": exit_hour,
            "xmm0": exit_minute,
            "remark": "",
            "excuse": 0,
        }

        url = f"{self._base_url}/punch/editwh3.php"
        resp = self._session.post(url, data=data, timeout=self._timeout)

        if "TimeWatch - Reject" in resp.text:
            logger.error("Timewatch web: rejected set_day for %s", day)
            return False

        logger.info(
            "Timewatch web: set_day %s -> %02d:%02d-%02d:%02d",
            day,
            entry_hour,
            entry_minute,
            exit_hour,
            exit_minute,
        )
        return True

    def clear_day(self, day: date) -> bool:
        """Clear attendance for a specific day by submitting empty hours."""
        self._ensure_logged_in()
        assert self._internal_id is not None

        date_str = f"{day.year}-{day.month}-{day.day}"
        data = {
            "e": self._internal_id,
            "tl": self._internal_id,
            "c": self._company,
            "d": date_str,
            "task0": 0,
            "taskdescr0": "",
            "what0": 1,
            "ehh0": "",
            "emm0": "",
            "xhh0": "",
            "xmm0": "",
            "remark": "",
            "excuse": 0,
        }

        url = f"{self._base_url}/punch/editwh3.php"
        resp = self._session.post(url, data=data, timeout=self._timeout)

        if "TimeWatch - Reject" in resp.text:
            logger.error("Timewatch web: rejected clear_day for %s", day)
            return False

        logger.info("Timewatch web: cleared day %s", day)
        return True
