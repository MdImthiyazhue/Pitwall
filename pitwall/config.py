"""Settings, all overridable from environment variables (12-factor style, for deployment)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from .env into the environment (real environment variables win)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")


def _env_list(name: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


FIRST_SEASON = 2023


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path(os.environ.get("PITWALL_DATA_DIR", ROOT / "cache"))
    web_dir: Path = Path(os.environ.get("PITWALL_WEB_DIR", ROOT / "web" / "dist"))
    # Optional language model for questions the built-in engine cannot parse.
    gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "")
    gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    # Tried in order when the main model is overloaded (503) or retired (404).
    gemini_fallbacks: list[str] = field(default_factory=lambda: _env_list("GEMINI_FALLBACK_MODELS") or ["gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-3.5-flash"])
    gemini_thinking: str = os.environ.get("GEMINI_THINKING", "low")      # low = faster tool planning; "" = model default
    # People holding one of these keys get unlimited AI use (header X-Access-Key).
    access_keys: list[str] = field(default_factory=lambda: _env_list("PITWALL_ACCESS_KEYS"))
    # Limits for AI (external model) answers by anonymous visitors. Built-in answers are unlimited.
    ai_per_ip_per_hour: int = int(os.environ.get("PITWALL_AI_PER_IP_PER_HOUR", "10"))
    ai_per_day: int = int(os.environ.get("PITWALL_AI_PER_DAY", "300"))
    # A loose abuse guard on everything else.
    requests_per_ip_per_minute: int = int(os.environ.get("PITWALL_REQ_PER_MIN", "120"))
    cors_origins: list[str] = field(default_factory=lambda: _env_list("PITWALL_CORS_ORIGINS") or ["*"])
    default_year: int = int(os.environ.get("PITWALL_DEFAULT_YEAR", "2026"))
    # Refresh stewards' decisions and Wikipedia in the background after each race weekend.
    auto_refresh: bool = os.environ.get("PITWALL_AUTO_REFRESH", "1") not in ("0", "false", "no")

    @property
    def seasons(self) -> list[int]:
        """Seasons with timing data (OpenF1 starts in 2023), newest first."""
        return list(range(self.default_year, FIRST_SEASON - 1, -1))


SETTINGS = Settings()
