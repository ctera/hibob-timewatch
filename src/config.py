import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(_PROJECT_ROOT / ".env")


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise EnvironmentError(f"Missing required environment variable: {name}")
    return value


def load_config(config_path: Path | None = None) -> dict:
    path = config_path or _PROJECT_ROOT / "config.yaml"
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    cfg["hibob"]["service_id"] = _require_env("HIBOB_SERVICE_ID")
    cfg["hibob"]["token"] = _require_env("HIBOB_TOKEN")
    cfg["timewatch"]["company_id"] = _require_env("TIMEWATCH_COMPANY_ID")
    cfg["timewatch"]["username"] = _require_env("TIMEWATCH_USERNAME")
    cfg["timewatch"]["password"] = _require_env("TIMEWATCH_PASSWORD")

    # Timewatch web credentials are optional (only needed for `daily` command).
    # Loaded from env vars, falling back to config.yaml values.
    tw_web = cfg.setdefault("timewatch_web", {})
    tw_web.setdefault("employee_number", os.getenv("TIMEWATCH_WEB_EMPLOYEE_NUMBER", ""))
    tw_web.setdefault("password", os.getenv("TIMEWATCH_WEB_PASSWORD", ""))

    return cfg


def get_project_root() -> Path:
    return _PROJECT_ROOT
