"""CalDAV calendar backend (Day 2) — stdlib only.

Speaks just enough CalDAV (RFC 4791) for the agent's needs:

- Read: `REPORT calendar-query` with a time-range filter over the
  configured collection; the multistatus response's `calendar-data`
  payloads are parsed with the shared ICS parser. If REPORT is not
  supported, falls back to a plain GET of the collection URL when it
  returns a text/calendar document.
- Book: `PUT` of a single-VEVENT .ics resource into the collection.

Credentials come from the environment only (CALDAV_URL /
CALDAV_USERNAME / CALDAV_PASSWORD via Settings) — never from code,
never written to disk by this module. The HTTP transport is injectable
so tests can run against a local fake CalDAV server.
"""
from __future__ import annotations

import base64
import http.client
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from .calendar import CalendarEvent, EventListCalendar
from .ics import format_dt, make_event_ics, parse_events

_QUERY_TEMPLATE = """<?xml version="1.0" encoding="utf-8" ?>
<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:prop><C:calendar-data/></D:prop>
  <C:filter>
    <C:comp-filter name="VCALENDAR">
      <C:comp-filter name="VEVENT">
        <C:time-range start="{start}" end="{end}"/>
      </C:comp-filter>
    </C:comp-filter>
  </C:filter>
</C:calendar-query>"""


def _basic_auth_transport(username: str, password: str):
    def transport(method: str, url: str, body: bytes | None,
                  headers: dict) -> tuple:
        parsed = urllib.parse.urlparse(url)
        conn_cls = (http.client.HTTPSConnection if parsed.scheme == "https"
                    else http.client.HTTPConnection)
        conn = conn_cls(parsed.hostname, parsed.port, timeout=20)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        hdrs = dict(headers or {})
        if username:
            token = base64.b64encode(
                f"{username}:{password}".encode()).decode()
            hdrs["Authorization"] = f"Basic {token}"
        try:
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()
    return transport


class CalDavCalendar(EventListCalendar):
    def __init__(self, url: str, username: str = "", password: str = "",
                 transport=None, lookahead_days: int = 60,
                 now: datetime | None = None):
        super().__init__()
        if not url:
            raise ValueError("CALENDAR_MODE=caldav needs CALDAV_URL")
        self._url = url.rstrip("/") + "/"
        self._transport = transport or _basic_auth_transport(
            username, password)
        now = now or datetime.now(timezone.utc)
        self._load(now - timedelta(days=7),
                   now + timedelta(days=lookahead_days))

    # -- read ---------------------------------------------------------------
    def _load(self, start: datetime, end: datetime) -> None:
        query = _QUERY_TEMPLATE.format(start=format_dt(start),
                                       end=format_dt(end))
        status, body = self._transport(
            "REPORT", self._url, query.encode(),
            {"Content-Type": "application/xml; charset=utf-8",
             "Depth": "1"})
        texts: list = []
        if status == 207:
            root = ET.fromstring(body)
            for elem in root.iter():
                if elem.tag.endswith("calendar-data") and elem.text:
                    texts.append(elem.text)
        if not texts:
            # Fallback: some collections serve a plain ICS document.
            status, body = self._transport("GET", self._url, None, {})
            if status == 200 and b"BEGIN:VCALENDAR" in body:
                texts.append(body.decode("utf-8", "replace"))
            elif status not in (200, 207):
                raise RuntimeError(
                    f"CalDAV read failed: REPORT/GET -> HTTP {status}")
        for text in texts:
            for raw in parse_events(text):
                self._events.append(CalendarEvent(
                    title=raw.get("summary", "(busy)"),
                    start=raw["start"], end=raw["end"]))

    # -- write --------------------------------------------------------------
    def _persist_booking(self, event: CalendarEvent) -> None:
        uid = f"{uuid.uuid4().hex}@inbox-gatekeeper"
        resource = f"{self._url}{uid}.ics"
        body = make_event_ics(uid, event.title, event.start,
                              event.end).encode()
        status, _ = self._transport(
            "PUT", resource, body,
            {"Content-Type": "text/calendar; charset=utf-8"})
        if status not in (200, 201, 204):
            raise RuntimeError(f"CalDAV booking PUT failed: HTTP {status}")
