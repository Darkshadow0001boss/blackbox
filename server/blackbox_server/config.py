"""Environment configuration for BlackBox server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Load .env from repo root or current working directory if present
_repo_env = Path(__file__).resolve().parents[2] / ".env"
if _repo_env.exists():
    load_dotenv(_repo_env)
else:
    load_dotenv()


@dataclass(frozen=True)
class Settings:
    db_path: str
    host: str
    port: int
    api_key: str | None
    anthropic_api_key: str | None
    diagnosis_model: str
    cost_alert_usd: float


def get_settings() -> Settings:
    """Read current settings from environment variables."""
    cost_raw = os.getenv("COST_ALERT_USD", "0.50")
    try:
        cost_alert = float(cost_raw)
    except ValueError:
        cost_alert = 0.50

    port_raw = os.getenv("BLACKBOX_PORT", "8000")
    try:
        port = int(port_raw)
    except ValueError:
        port = 8000

    return Settings(
        db_path=os.getenv("BLACKBOX_DB", "./blackbox.db"),
        host=os.getenv("BLACKBOX_HOST", "0.0.0.0"),
        port=port,
        api_key=os.getenv("BLACKBOX_API_KEY") or None,
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        diagnosis_model=os.getenv("BLACKBOX_DIAGNOSIS_MODEL", "claude-sonnet-5-5"),
        cost_alert_usd=cost_alert,
    )
