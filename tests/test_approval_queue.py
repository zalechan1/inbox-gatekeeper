"""Approval queue store + agent-loop integration (Day 2)."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agent_loop import AgentLoop
from src.approval_queue import ApprovalQueue
from src.audit import AuditTrail
from src.calendar import MockCalendar
from src.classifier import LocalClassifier
from src.config import Settings
from src.killswitch import KillSwitch
from src.mailbox import MockMailbox
from src.mailer import Mailer
from src.monitor import Monitor
from src.policy import PolicyEngine

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "fixtures", "mock_mailbox")
NOW = datetime(2026, 11, 28, 8, 0,
               tzinfo=timezone(timedelta(hours=8)))


class TestApprovalQueueStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "queue.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_decide_persist_reload(self):
        queue = ApprovalQueue(self.path)
        entry = queue.add(email_id="m1", sender="a@b.c", subject="Hi",
                          reason="needs approval", action="book_calendar",
                          payload={"title": "T", "start": "s", "end": "e"})
        self.assertEqual(entry["status"], "pending")
        decided = queue.decide(entry["queue_id"], "approved",
                               result="executed")
        self.assertEqual(decided["status"], "approved")
        self.assertEqual(decided["result"], "executed")
        self.assertTrue(decided["decided_at"])
        # A fresh instance sees the persisted decision.
        reloaded = ApprovalQueue(self.path)
        self.assertEqual(reloaded.get(entry["queue_id"])["status"],
                         "approved")
        self.assertEqual(reloaded.list("approved")[0]["queue_id"],
                         entry["queue_id"])
        self.assertEqual(reloaded.list("pending"), [])

    def test_decide_is_idempotent_and_validates(self):
        queue = ApprovalQueue(self.path)
        entry = queue.add("m1", "a@b.c", "s", "r")
        queue.decide(entry["queue_id"], "rejected")
        again = queue.decide(entry["queue_id"], "approved")
        self.assertEqual(again["status"], "rejected")
        with self.assertRaises(ValueError):
            queue.decide(entry["queue_id"], "maybe")
        self.assertIsNone(queue.decide("nonexistent", "approved"))


class TestLoopWritesToStore(unittest.TestCase):
    def test_queued_items_land_in_store_with_actions(self):
        tmp = tempfile.TemporaryDirectory()
        queue_path = os.path.join(tmp.name, "queue.json")
        settings = Settings(auto_reply_allowlist=set(),
                            fixtures_dir=FIXTURES, traces_dir=tmp.name)
        store = ApprovalQueue(queue_path)
        mailbox = MockMailbox(FIXTURES)
        loop = AgentLoop(
            mailbox, MockCalendar(FIXTURES), LocalClassifier(),
            PolicyEngine(settings), Mailer(mailbox, PolicyEngine(settings)),
            KillSwitch(), AuditTrail(tmp.name), Monitor(quiet=True),
            settings, approval_queue=store)
        result = loop.run(now=NOW)
        self.assertGreaterEqual(result.queued, 1)
        pending = store.list("pending")
        self.assertEqual(len(pending), result.queued)
        # m001's denied booking is queued as an executable book_calendar.
        book_entries = [e for e in pending
                        if e["action"] == "book_calendar"]
        self.assertEqual(len(book_entries), 1)
        self.assertEqual(book_entries[0]["email_id"], "m001")
        self.assertIn("start", book_entries[0]["payload"])
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
