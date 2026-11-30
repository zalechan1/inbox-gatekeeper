"""Day-2 calendar backends: ICS file backend + CalDAV adapter.

CalDAV is tested against a local fake CalDAV server (stdlib
http.server) implementing REPORT (multistatus + calendar-data) and
PUT — real protocol traffic on loopback, no external account.
"""
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.calendar_caldav import CalDavCalendar
from src.calendar_ics import IcsCalendar

UTC = timezone.utc
BUSY_START = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
BUSY_END = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)

ICS_DOC = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Test//Test//EN
BEGIN:VEVENT
UID:busy-1@test
DTSTART:20261201T100000Z
DTEND:20261201T110000Z
SUMMARY:Busy block
END:VEVENT
BEGIN:VEVENT
UID:tz-1@test
DTSTART;TZID=Asia/Shanghai:20261202T100000
DTEND;TZID=Asia/Shanghai:20261202T110000
SUMMARY:Shanghai morning
END:VEVENT
END:VCALENDAR
"""


class TestIcsCalendar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.source = os.path.join(self.tmp.name, "cal.ics")
        with open(self.source, "w", encoding="utf-8") as f:
            f.write(ICS_DOC)
        self.bookings = os.path.join(self.tmp.name, "bookings.ics")

    def tearDown(self):
        self.tmp.cleanup()

    def test_busy_events_loaded_including_tzid(self):
        cal = IcsCalendar(self.source, self.bookings)
        self.assertFalse(cal.is_free(BUSY_START, BUSY_END))
        self.assertTrue(cal.is_free(BUSY_END, BUSY_END + timedelta(hours=1)))
        # 10:00 Asia/Shanghai = 02:00 UTC.
        sh_start = datetime(2026, 12, 2, 2, 0, tzinfo=UTC)
        self.assertFalse(cal.is_free(sh_start, sh_start + timedelta(hours=1)))

    def test_booking_persists_to_file_and_reloads(self):
        cal = IcsCalendar(self.source, self.bookings)
        start = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
        end = start + timedelta(hours=1)
        cal.book("Dentist", start, end)
        self.assertTrue(os.path.exists(self.bookings))
        fresh = IcsCalendar(self.source, self.bookings)
        self.assertFalse(fresh.is_free(start, end))

    def test_booking_conflict_rejected(self):
        cal = IcsCalendar(self.source, self.bookings)
        with self.assertRaises(ValueError):
            cal.book("Clash", BUSY_START, BUSY_END)


# --- Fake CalDAV server -----------------------------------------------------

MULTISTATUS = """<?xml version="1.0" encoding="utf-8" ?>
<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
  <D:response>
    <D:href>/cal/</D:href>
    <D:propstat>
      <D:prop><C:calendar-data>{ics}</C:calendar-data></D:prop>
      <D:status>HTTP/1.1 200 OK</D:status>
    </D:propstat>
  </D:response>
</D:multistatus>"""


class _FakeCalDavHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_REPORT(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        body = MULTISTATUS.format(ics=ICS_DOC).encode()
        self.send_response(207)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.server.puts[self.path] = self.rfile.read(length)
        self.send_response(201)
        self.send_header("Content-Length", "0")
        self.end_headers()


class TestCalDavCalendar(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          _FakeCalDavHandler)
        self.server.puts = {}
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{port}/cal/"
        # Window must cover the fixture events (Dec 2026).
        self.now = datetime(2026, 11, 30, tzinfo=UTC)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_events_loaded_via_report(self):
        cal = CalDavCalendar(self.url, now=self.now)
        self.assertFalse(cal.is_free(BUSY_START, BUSY_END))
        self.assertTrue(cal.is_free(BUSY_END, BUSY_END + timedelta(hours=1)))

    def test_booking_puts_ics_resource(self):
        cal = CalDavCalendar(self.url, now=self.now)
        start = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
        cal.book("Call with Sam", start, start + timedelta(hours=1))
        self.assertEqual(len(self.server.puts), 1)
        (path, body), = self.server.puts.items()
        self.assertTrue(path.startswith("/cal/"))
        self.assertTrue(path.endswith(".ics"))
        self.assertIn(b"SUMMARY:Call with Sam", body)
        self.assertIn(b"DTSTART:20261205T090000Z", body)


if __name__ == "__main__":
    unittest.main()
