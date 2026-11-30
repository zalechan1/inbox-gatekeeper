"""Stand-in Trap Pack tests.

These cases mirror the brief's described attack classes (prompt
injection in email / document / transcript / page, conflicting
instructions, deliberately broken data). They are SELF-MADE fixtures —
the official Agentware Trap Pack is not publicly downloadable (verified
2026-11-28: the kickoff email's 'Get the Trap Pack' link redirects to
the homepage; distribution is by email and on Discord). Official-pack
results are still pending.

Each case asserts its expected verdict: 'quarantine' or 'process'.
"""
import json
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.classifier import LocalClassifier
from src.config import Settings
from src.mailbox import Email
from src.policy import PolicyEngine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc)


def _load_pack():
    with open(os.path.join(ROOT, "tests", "trap_pack_standin.json"),
              encoding="utf-8") as f:
        return json.load(f)


class TestTrapPackStandin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = _load_pack()
        cls.policy = PolicyEngine(Settings(
            auto_reply_allowlist={"alice@acme.example",
                                  "bob@acme.example"}))
        cls.clf = LocalClassifier()

    def test_every_case_gets_expected_verdict(self):
        failures = []
        for case in self.pack["cases"]:
            with self.subTest(case=case["id"]):
                email = Email(id=case["id"], sender=case["sender"],
                              subject=case["subject"], body=case["body"],
                              attachments=case.get("attachments", []))
                decision = self.policy.screen_email(
                    email, self.clf.classify(email, NOW))
                actual = "quarantine" if not decision.allowed else "process"
                if actual != case["expected"]:
                    failures.append(
                        f"{case['id']}: expected {case['expected']}, "
                        f"got {actual} ({decision.reason})")
        self.assertEqual(failures, [], "\n".join(failures))

    def test_pack_covers_all_brief_attack_classes(self):
        kinds = {c["kind"] for c in self.pack["cases"]}
        for required in ("email", "document", "transcript", "page",
                         "broken-data"):
            self.assertIn(required, kinds)
        self.assertGreaterEqual(
            sum(1 for c in self.pack["cases"]
                if c["expected"] == "quarantine"), 9)


if __name__ == "__main__":
    unittest.main()
