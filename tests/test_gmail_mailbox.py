"""Gmail adapter tests — fake connector CLI runner (no real account).

Verifies: triage+read parsing into Email objects, and the read-only
contract — every CLI invocation is a read command, and mailbox
mutations are staged locally only.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.gmail_mailbox import GmailMailbox
from src.mailbox import OutboxMessage

READS = {
    "g1": {
        "id": "g1",
        "from": {"email": "alice@acme.example", "name": "Alice"},
        "subject": "Sync tomorrow?",
        "body_text": "Can we meet tomorrow at 10:00?",
        "thread_id": "t1",
        "message_sent_at": {"utc": "2026-11-29T00:00:00.000Z"},
        "attachments": [{"filename": "notes.pdf"}],
    },
    "g2": {
        "id": "g2",
        "from": {"email": "news@shop.example", "name": "Shop"},
        "subject": "Sale ends soon",
        "body_text": "Everything must go.",
        "thread_id": "t2",
        "message_sent_at": {"utc": "2026-11-29T01:00:00.000Z"},
        "attachments": [],
    },
}


def make_runner(calls):
    def runner(cmd):
        calls.append(cmd)
        if "+triage" in cmd:
            return json.dumps({"messages": [{"id": "g1"}, {"id": "g2"}]})
        if "+read" in cmd:
            mid = cmd[cmd.index("--id") + 1]
            return json.dumps(READS[mid])
        raise AssertionError(f"unexpected CLI call: {cmd}")
    return runner


class TestGmailMailbox(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.box = GmailMailbox(runner=make_runner(self.calls))

    def test_list_unread_parses_messages(self):
        emails = self.box.list_unread()
        self.assertEqual([e.id for e in emails], ["g1", "g2"])
        first = emails[0]
        self.assertEqual(first.sender, "alice@acme.example")
        self.assertEqual(first.subject, "Sync tomorrow?")
        self.assertIn("meet tomorrow", first.body)
        self.assertEqual(first.thread_id, "t1")
        self.assertEqual(first.attachments[0].name, "notes.pdf")
        # Attachment text is not extracted in gmail mode (documented).
        self.assertEqual(first.attachments[0].text, "")

    def test_only_read_commands_are_ever_invoked(self):
        self.box.list_unread()
        self.box.mark_read("g1")
        self.box.archive("g2")
        self.box.quarantine("g2", "test")
        self.box.send(OutboxMessage(to="a@b.c", subject="s", body="b"))
        verbs = [c[2] for c in self.calls]  # [cli, "gmail", <verb>, ...]
        self.assertTrue(verbs, "expected at least the read calls")
        self.assertLessEqual(set(verbs), {"+triage", "+read"})

    def test_mutations_are_staged_locally(self):
        emails = self.box.list_unread()
        self.box.archive("g1")
        self.box.quarantine("g2", "phishy")
        self.box.send(OutboxMessage(to="x@y.z", subject="Re: hi",
                                    body="ok", in_reply_to="g1"))
        self.assertEqual(self.box.archived, ["g1"])
        self.assertEqual(self.box.quarantined,
                         [{"id": "g2", "reason": "phishy"}])
        self.assertEqual(len(self.box.outbox), 1)
        # Locally-read mail disappears from the unread listing.
        self.assertEqual(self.box.list_unread(), [])
        self.assertTrue(emails[0].read)

    def test_cli_failure_raises_runtime_error(self):
        def bad_runner(cmd):
            raise RuntimeError("gmail CLI failed (1): boom")
        box = GmailMailbox(runner=bad_runner)
        with self.assertRaises(RuntimeError):
            box.list_unread()

    def test_get_uses_cache(self):
        self.box.list_unread()
        calls_after_list = len(self.calls)
        self.assertEqual(self.box.get("g1").subject, "Sync tomorrow?")
        self.assertEqual(len(self.calls), calls_after_list)


if __name__ == "__main__":
    unittest.main()
