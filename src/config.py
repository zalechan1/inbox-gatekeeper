"""Configuration: env-driven, stdlib only. Mock mode is the default.

The agent never reads credentials from anywhere except the environment
(.env file for local runs). No key is ever required to run in mock mode.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (no third-party dependency).

    Later definitions win inside the file (standard dotenv behaviour),
    so a judge appending ``AUTO_REPLY_ALLOWLIST=...`` below the empty
    default copied from .env.example actually takes effect — the
    earlier first-wins version silently ignored the appended line and
    the demo run booked/replied nothing (found in the Day 3 fresh-clone
    rehearsal). Variables already present in the real environment
    still win over the file.
    """
    if not os.path.exists(path):
        return
    parsed: dict[str, str] = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            parsed[key.strip()] = value.strip()
    for key, value in parsed.items():
        os.environ.setdefault(key, value)


@dataclass
class Settings:
    model_provider: str = ""          # e.g. "gemini" — empty = local classifier
    model_name: str = "gemini-2.5-flash"
    model_api_key: str = ""
    model_base_url: str = ""
    mailbox_mode: str = "mock"        # mock | gmail (gmail = Day 2, read-only)
    calendar_mode: str = "mock"       # mock | ics | caldav (Day 2)
    auto_reply_allowlist: set = field(default_factory=set)
    sender_blocklist: set = field(default_factory=set)
    max_run_cost_usd: float = 0.0     # 0 = no paid calls allowed
    max_actions_per_run: int = 50
    kill_file: str = "STOP"           # creating this file halts the run
    fixtures_dir: str = "fixtures/mock_mailbox"
    traces_dir: str = "traces"
    # --- Day 2: real adapters (all credentials from env only) ---
    gmail_cli: str = "hatch_gws_cli"  # connector CLI binary (gmail read path)
    gmail_max_messages: int = 20      # cap on unread fetched per run
    ics_path: str = ""                # ICS file path or http(s) URL (busy events)
    ics_bookings_path: str = "bookings.ics"  # where ICS bookings are appended
    caldav_url: str = ""              # CalDAV calendar collection URL
    caldav_username: str = ""
    caldav_password: str = ""         # env only — never in code or repo
    approval_queue_file: str = "traces/approval_queue.json"
    dashboard_host: str = "127.0.0.1"  # local only, never exposed
    dashboard_port: int = 8765

    @property
    def live_model_enabled(self) -> bool:
        return bool(self.model_provider and self.model_api_key)


def _parse_csv(value: str) -> set:
    return {item.strip().lower() for item in value.split(",") if item.strip()}


def load_settings(env_file: str = ".env") -> Settings:
    _load_dotenv(env_file)
    return Settings(
        model_provider=os.environ.get("MODEL_PROVIDER", "").strip().lower(),
        model_name=os.environ.get("MODEL_NAME", "gemini-2.5-flash").strip(),
        model_api_key=os.environ.get("MODEL_API_KEY", "").strip(),
        model_base_url=os.environ.get("MODEL_BASE_URL", "").strip(),
        mailbox_mode=os.environ.get("MAILBOX_MODE", "mock").strip().lower(),
        calendar_mode=os.environ.get("CALENDAR_MODE", "mock").strip().lower(),
        auto_reply_allowlist=_parse_csv(os.environ.get("AUTO_REPLY_ALLOWLIST", "")),
        sender_blocklist=_parse_csv(os.environ.get("SENDER_BLOCKLIST", "")),
        max_run_cost_usd=float(os.environ.get("MAX_RUN_COST_USD", "0") or 0),
        max_actions_per_run=int(os.environ.get("MAX_ACTIONS_PER_RUN", "50") or 50),
        kill_file=os.environ.get("KILL_FILE", "STOP"),
        fixtures_dir=os.environ.get("FIXTURES_DIR", "fixtures/mock_mailbox"),
        traces_dir=os.environ.get("TRACES_DIR", "traces"),
        gmail_cli=os.environ.get("GMAIL_CLI", "hatch_gws_cli").strip(),
        gmail_max_messages=int(
            os.environ.get("GMAIL_MAX_MESSAGES", "20") or 20),
        ics_path=os.environ.get("ICS_PATH", "").strip(),
        ics_bookings_path=os.environ.get(
            "ICS_BOOKINGS_PATH", "bookings.ics").strip(),
        caldav_url=os.environ.get("CALDAV_URL", "").strip(),
        caldav_username=os.environ.get("CALDAV_USERNAME", "").strip(),
        caldav_password=os.environ.get("CALDAV_PASSWORD", ""),
        approval_queue_file=os.environ.get(
            "APPROVAL_QUEUE_FILE", "traces/approval_queue.json").strip(),
        dashboard_host=os.environ.get("DASHBOARD_HOST", "127.0.0.1").strip(),
        dashboard_port=int(os.environ.get("DASHBOARD_PORT", "8765") or 8765),
    )
