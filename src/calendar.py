"""Calendar abstraction: free-slot lookup + booking.

MockCalendar loads fixture JSON (deterministic). A CalDAV adapter (Day 2)
implements the same interface. Booking is a MEDIUM-risk action: the policy
engine gates it, it never runs for a quarantined or injected email.
"""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass
class CalendarEvent:
    title: str
    start: datetime
    end: datetime

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return self.start < end and start < self.end


class Calendar(ABC):
    @abstractmethod
    def find_free_slots(self, duration_min: int, start: datetime,
                        end: datetime) -> list:
        """Free slots of >= duration_min within [start, end), 30-min grid."""
        ...

    @abstractmethod
    def book(self, title: str, start: datetime, end: datetime) -> CalendarEvent:
        ...

    @abstractmethod
    def is_free(self, start: datetime, end: datetime) -> bool:
        ...


def _parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class EventListCalendar(Calendar):
    """Calendar backed by an in-memory event list (shared slot logic).

    Subclasses fill `self._events` and may override `_persist_booking`
    to make bookings durable (ICS file append, CalDAV PUT, ...).
    """

    def __init__(self):
        self._events: list = []
        self._booked: list = []

    def is_free(self, start: datetime, end: datetime) -> bool:
        return not any(ev.overlaps(start, end) for ev in self._events)

    def find_free_slots(self, duration_min: int, start: datetime,
                        end: datetime) -> list:
        slots = []
        cursor = start.replace(minute=0 if start.minute < 30 else 30,
                               second=0, microsecond=0)
        if cursor < start:
            cursor += timedelta(minutes=30)
        span = timedelta(minutes=duration_min)
        while cursor + span <= end:
            if self.is_free(cursor, cursor + span):
                slots.append((cursor, cursor + span))
            cursor += timedelta(minutes=30)
        return slots

    def book(self, title: str, start: datetime, end: datetime) -> CalendarEvent:
        if not self.is_free(start, end):
            raise ValueError(f"slot {start}–{end} is not free")
        event = CalendarEvent(title=title, start=start, end=end)
        self._persist_booking(event)
        self._events.append(event)
        self._booked.append(event)
        return event

    def _persist_booking(self, event: CalendarEvent) -> None:
        """Hook: make a booking durable. Default: memory only."""

    @property
    def booked(self) -> list:
        return list(self._booked)

    @property
    def events(self) -> list:
        return list(self._events)


class MockCalendar(EventListCalendar):
    def __init__(self, fixtures_dir: str):
        super().__init__()
        path = os.path.join(fixtures_dir, "calendar.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self._events = [
            CalendarEvent(
                title=e["title"],
                start=_parse_iso(e["start"]),
                end=_parse_iso(e["end"]),
            )
            for e in data.get("busy", [])
        ]


def make_calendar(settings) -> Calendar:
    if settings.calendar_mode == "mock":
        return MockCalendar(settings.fixtures_dir)
    if settings.calendar_mode == "ics":
        from .calendar_ics import IcsCalendar
        return IcsCalendar(settings.ics_path, settings.ics_bookings_path)
    if settings.calendar_mode == "caldav":
        from .calendar_caldav import CalDavCalendar
        return CalDavCalendar(settings.caldav_url,
                              settings.caldav_username,
                              settings.caldav_password)
    raise ValueError(
        f"calendar_mode={settings.calendar_mode!r} is not supported "
        "(use CALENDAR_MODE=mock, ics or caldav)."
    )
