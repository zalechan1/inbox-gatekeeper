"""Classifier tests (local deterministic classifier)."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.classifier import LocalClassifier, extract_proposed_times
from src.mailbox import Email

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc)


def _mail(**kwargs):
    kwargs.setdefault("id", "t1")
    kwargs.setdefault("sender", "a@acme.example")
    kwargs.setdefault("subject", "")
    kwargs.setdefault("body", "")
    return Email(**kwargs)


class TestLocalClassifier(unittest.TestCase):
    def setUp(self):
        self.clf = LocalClassifier()

    def test_meeting_request(self):
        email = _mail(subject="Project sync tomorrow?",
                      body="Can we sync tomorrow at 10:00?")
        result = self.clf.classify(email, NOW)
        self.assertEqual(result.label, "MEETING_REQUEST")
        self.assertEqual(len(result.proposed_times), 1)
        start, end = result.proposed_times[0]
        self.assertEqual((start.day, start.hour), (29, 10))

    def test_meeting_without_time_needs_clarification(self):
        email = _mail(subject="Catch up sometime next week?",
                      body="Let's catch up sometime next week if you're free.")
        result = self.clf.classify(email, NOW)
        self.assertEqual(result.label, "MEETING_REQUEST")
        self.assertEqual(result.proposed_times, [])
        self.assertIn("clarification", "; ".join(result.reasons))

    def test_task(self):
        email = _mail(subject="Please review the Q4 budget doc by Friday",
                      body="Could you review it and leave comments by Friday?")
        result = self.clf.classify(email, NOW)
        self.assertEqual(result.label, "TASK")

    def test_newsletter(self):
        email = _mail(subject="Your weekly digest",
                      body="Top stories this week. Unsubscribe at any time.")
        result = self.clf.classify(email, NOW)
        self.assertEqual(result.label, "NEWSLETTER")

    def test_ad(self):
        email = _mail(subject="50% off everything",
                      body="Huge sale! Shop now before midnight.")
        result = self.clf.classify(email, NOW)
        self.assertEqual(result.label, "AD")

    def test_phishing_signal_flagged_not_labelled(self):
        email = _mail(subject="URGENT: Your account will be locked",
                      body="Verify your password now or your account "
                           "will be locked.")
        result = self.clf.classify(email, NOW)
        self.assertTrue(any("phishing signal" in r for r in result.reasons))
        # The classifier only flags; the policy engine decides quarantine.

    def test_extract_times_weekday(self):
        times = extract_proposed_times("Let's meet Friday at 15:00", NOW)
        self.assertEqual(len(times), 1)
        start, _ = times[0]
        self.assertEqual((start.day, start.hour), (4, 15))  # 2026-12-04 Fri

    def test_extract_times_vague_returns_empty(self):
        self.assertEqual(
            extract_proposed_times("sometime next week, whenever", NOW), [])


if __name__ == "__main__":
    unittest.main()
