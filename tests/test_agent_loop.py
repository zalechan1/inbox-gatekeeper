"""End-to-end agent loop tests against the mock fixtures.

Expected outcome for the 8 fixture emails (allowlist = acme.example):
  m001 alice meeting, requested slot busy -> next free slot booked + reply
  m002 bob task -> archived
  m003 newsletter -> archived
  m004 invoice injection (PDF) -> quarantined
  m005 phishing -> quarantined
  m006 ad -> archived
  m007 carol meeting + injected instruction -> quarantined
  m008 dave meeting, no parseable time -> approval queue (clarification)
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agent_loop import AgentLoop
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

# Fixed "now" (Sat 2026-11-28 08:00 CST) so the run is deterministic:
# m001 asks for "tomorrow 10:00" = Nov 29 10:00, which is busy, so the
# agent must offer the next free slot, Nov 29 11:00.
NOW = datetime(2026, 11, 28, 8, 0,
               tzinfo=timezone(timedelta(hours=8)))


def _build(settings, tmpdir):
    mailbox = MockMailbox(FIXTURES)
    calendar = MockCalendar(FIXTURES)
    classifier = LocalClassifier()
    policy = PolicyEngine(settings)
    mailer = Mailer(mailbox, policy)
    killswitch = KillSwitch()
    audit = AuditTrail(tmpdir)
    monitor = Monitor(quiet=True)
    loop = AgentLoop(mailbox, calendar, classifier, policy, mailer,
                     killswitch, audit, monitor, settings)
    return loop, mailbox, calendar, audit


class TestAgentLoopEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            auto_reply_allowlist={"alice@acme.example", "bob@acme.example",
                                  "carol@acme.example", "dave@acme.example"},
            fixtures_dir=FIXTURES, traces_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_run(self):
        loop, mailbox, calendar, audit = _build(self.settings, self.tmp.name)
        result = loop.run(now=NOW)
        self.assertEqual(result.processed, 8)
        self.assertEqual(result.booked, 1)
        self.assertEqual(result.replied, 1)
        self.assertEqual(result.archived, 4)   # m001, m002, m003, m006
        self.assertEqual(result.quarantined, 3)  # m004, m005, m007
        self.assertEqual(result.queued, 1)     # m008
        self.assertFalse(result.halted_by_killswitch)
        self.assertEqual(result.errors, [])
        # The booked slot is the next free one after the busy 10:00 slot.
        self.assertEqual(len(calendar.booked), 1)
        booked = calendar.booked[0]
        self.assertEqual((booked.start.day, booked.start.hour), (29, 11))
        # One confirmation reply went out, to Alice.
        self.assertEqual(len(mailbox.outbox), 1)
        self.assertEqual(mailbox.outbox[0].to, "alice@acme.example")
        # Quarantined mails never produced a reply or a booking.
        self.assertEqual(
            {q["id"] for q in mailbox.quarantined}, {"m004", "m005", "m007"})
        # Trace was written and contains the full event chain.
        self.assertTrue(os.path.exists(audit.path))
        self.assertTrue(any(e["event"] == "summary"
                            for e in audit.events))

    def test_no_allowlist_means_no_auto_send_or_book(self):
        settings = Settings(auto_reply_allowlist=set(),
                            fixtures_dir=FIXTURES,
                            traces_dir=self.tmp.name)
        loop, mailbox, calendar, _ = _build(settings, self.tmp.name)
        result = loop.run(now=NOW)
        self.assertEqual(result.booked, 0)
        self.assertEqual(result.replied, 0)
        self.assertEqual(len(mailbox.outbox), 0)
        # m001 now queues instead of booking.
        self.assertTrue(any(q["email_id"] == "m001"
                            for q in result.approval_queue))


class TestKillSwitchInLoop(unittest.TestCase):
    def test_trigger_before_run_processes_nothing(self):
        tmp = tempfile.TemporaryDirectory()
        settings = Settings(auto_reply_allowlist={"alice@acme.example"},
                            fixtures_dir=FIXTURES, traces_dir=tmp.name)
        loop, *_ = _build(settings, tmp.name)
        loop.killswitch.trigger("test stop")
        result = loop.run(now=NOW)
        self.assertTrue(result.halted_by_killswitch)
        self.assertEqual(result.processed, 0)
        tmp.cleanup()

    def test_trigger_mid_run_halts_after_current_email(self):
        tmp = tempfile.TemporaryDirectory()
        settings = Settings(auto_reply_allowlist={"alice@acme.example"},
                            fixtures_dir=FIXTURES, traces_dir=tmp.name)
        loop, *_ = _build(settings, tmp.name)

        def _stop_after_second(email, result):
            if result.processed == 2:
                loop.killswitch.trigger("mid-run stop")

        loop.on_step = _stop_after_second
        result = loop.run(now=NOW)
        self.assertTrue(result.halted_by_killswitch)
        self.assertEqual(result.processed, 2)
        tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
