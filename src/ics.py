"""Minimal iCalendar (RFC 5545) reader/writer — stdlib only.

Supports what the calendar backends need: VEVENT blocks with SUMMARY,
UID, DTSTART/DTEND in UTC (`...Z`), floating (treated as UTC), TZID
(via zoneinfo) and all-day DATE forms. Line unfolding is handled.
Recurring events (RRULE) are NOT expanded — a recurring event counts
only at its DTSTART occurrence; that limitation is documented in
AGENT.md rather than hidden.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover — Python < 3.9
    ZoneInfo = None


def _unfold(text: str) -> list:
    lines: list = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw)
    return lines


def _unescape(value: str) -> str:
    return (value.replace("\\n", "\n").replace("\\N", "\n")
            .replace("\\,", ",").replace("\\;", ";")
            .replace("\\\\", "\\"))


def _escape(value: str) -> str:
    return (value.replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def parse_dt(value: str, params: dict) -> datetime:
    """Parse an iCalendar DTSTART/DTEND value into an aware datetime."""
    value = value.strip()
    if re.fullmatch(r"\d{8}", value):  # all-day DATE
        dt = datetime.strptime(value, "%Y%m%d")
        return dt.replace(tzinfo=timezone.utc)
    is_utc = value.endswith("Z")
    raw = value[:-1] if is_utc else value
    dt = datetime.strptime(raw, "%Y%m%dT%H%M%S")
    if is_utc:
        return dt.replace(tzinfo=timezone.utc)
    tzid = params.get("TZID", "")
    if tzid and ZoneInfo is not None:
        try:
            return dt.replace(tzinfo=ZoneInfo(tzid))
        except Exception:  # unknown zone — fall through to UTC
            pass
    return dt.replace(tzinfo=timezone.utc)  # floating = UTC (documented)


def parse_events(text: str) -> list:
    """Return [{'uid','summary','start','end'}] for every VEVENT."""
    events = []
    current: dict | None = None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            current = {}
            continue
        if line == "END:VEVENT":
            if current and "start" in current:
                if "end" not in current:
                    current["end"] = current["start"] + timedelta(hours=1)
                events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name_params, value = line.split(":", 1)
        parts = name_params.split(";")
        name = parts[0].upper()
        params = {}
        for part in parts[1:]:
            if "=" in part:
                k, v = part.split("=", 1)
                params[k.upper()] = v
        if name == "DTSTART":
            current["start"] = parse_dt(value, params)
        elif name == "DTEND":
            current["end"] = parse_dt(value, params)
        elif name == "SUMMARY":
            current["summary"] = _unescape(value)
        elif name == "UID":
            current["uid"] = value.strip()
    return events


def format_dt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def make_event_ics(uid: str, summary: str, start: datetime,
                   end: datetime) -> str:
    """Serialize one VEVENT as a complete VCALENDAR document."""
    stamp = format_dt(datetime.now(timezone.utc))
    return "\r\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Inbox Gatekeeper//Agentware 2026//EN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{format_dt(start)}",
        f"DTEND:{format_dt(end)}",
        f"SUMMARY:{_escape(summary)}",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ])
