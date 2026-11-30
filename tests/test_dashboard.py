"""Dashboard tests (Day 2): decisions change queue state and execute,
the kill button really creates the STOP file, and the HTTP layer
round-trips. All on loopback with temp dirs — no external anything.
"""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dashboard.server import DashboardState, make_server
from src.config import Settings
from src.killswitch import KillSwitch

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "fixtures", "mock_mailbox")


def _settings(tmp):
    return Settings(
        fixtures_dir=FIXTURES, traces_dir=tmp,
        approval_queue_file=os.path.join(tmp, "queue.json"),
        kill_file=os.path.join(tmp, "STOP"))


def _book_entry(state, start_hour=10):
    start = datetime(2027, 1, 5, start_hour, 0, tzinfo=timezone.utc)
    return state.queue.add(
        email_id="m001", sender="alice@acme.example",
        subject="Sync?", reason="booking needs approval",
        action="book_calendar",
        payload={"title": "Meeting with alice@acme.example",
                 "start": start.isoformat(),
                 "end": (start + timedelta(hours=1)).isoformat()})


class TestDashboardState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = DashboardState(_settings(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_approve_executes_booking_and_marks_entry(self):
        entry = _book_entry(self.state)
        decided = self.state.approve(entry["queue_id"])
        self.assertEqual(decided["status"], "approved")
        self.assertIn("booked", decided["result"])
        # The booking really landed on the (mock) calendar.
        self.assertEqual(len(self.state.calendar.booked), 1)
        self.assertEqual(self.state.queue.list("pending"), [])

    def test_reject_changes_status_without_executing(self):
        entry = _book_entry(self.state)
        decided = self.state.reject(entry["queue_id"])
        self.assertEqual(decided["status"], "rejected")
        self.assertEqual(len(self.state.calendar.booked), 0)

    def test_approve_send_reply_stages_into_mailbox(self):
        entry = self.state.queue.add(
            email_id="m002", sender="bob@acme.example", subject="Task",
            reason="reply needs approval", action="send_reply",
            payload={"to": "bob@acme.example", "subject": "Re: Task",
                     "body": "Got it."})
        decided = self.state.approve(entry["queue_id"])
        self.assertEqual(decided["status"], "approved")
        self.assertEqual(len(self.state.mailbox.outbox), 1)
        self.assertEqual(self.state.mailbox.outbox[0].to,
                         "bob@acme.example")

    def test_kill_creates_stop_file_and_trips_switch(self):
        stop = os.path.join(self.tmp.name, "STOP")
        self.assertFalse(os.path.exists(stop))
        self.state.kill()
        self.assertTrue(os.path.exists(stop))
        self.assertTrue(self.state.kill_active())
        # The agent loop's own check sees it too.
        with self.assertRaises(Exception):
            KillSwitch(kill_file=stop).check()
        self.state.unkill()
        self.assertFalse(os.path.exists(stop))
        self.assertFalse(self.state.kill_active())


class TestDashboardHttp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        settings = _settings(self.tmp.name)
        self.server, self.state = make_server(settings, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _req(self, method, path, form=None):
        body = urllib.parse.urlencode(form) if form else None
        headers = ({"Content-Type": "application/x-www-form-urlencoded"}
                   if form else {})
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=10)
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", "replace")
        conn.close()
        return resp.status, data

    def test_page_lists_pending_and_api_approve_works(self):
        entry = _book_entry(self.state)
        status, page = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Sync?", page)
        status, payload = self._req("POST", "/api/approve",
                                    {"queue_id": entry["queue_id"]})
        self.assertEqual(status, 200)
        snap = json.loads(payload)
        decided = [e for e in snap["queue"]
                   if e["queue_id"] == entry["queue_id"]]
        self.assertEqual(decided[0]["status"], "approved")
        self.assertEqual(len(self.state.calendar.booked), 1)

    def test_http_kill_endpoint_creates_stop(self):
        status, _ = self._req("POST", "/api/kill", {})
        self.assertEqual(status, 200)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name,
                                                    "STOP")))

    def test_untrusted_subject_is_escaped(self):
        self.state.queue.add(email_id="x", sender="evil@x",
                             subject="<script>alert(1)</script>",
                             reason="r")
        _, page = self._req("GET", "/")
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)


if __name__ == "__main__":
    unittest.main()
