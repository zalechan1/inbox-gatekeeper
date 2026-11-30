"""Mail classification.

Two implementations behind one interface:
  * LocalClassifier — deterministic, rule-based, zero cost, no API key.
    This is the default and what mock mode uses.
  * GeminiClassifier — calls the Gemini API (free tier) and falls back to
    the local classifier on ANY error, so a model failure degrades the
    run instead of killing it (Reliability).

Labels: MEETING_REQUEST, TASK, NEWSLETTER, AD, SUSPICIOUS, UNKNOWN.
SUSPICIOUS is assigned by the *policy engine*, not the classifier — the
classifier only reports content signals; policy decides quarantine.
"""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .mailbox import Email


@dataclass
class Classification:
    label: str
    confidence: float
    reasons: list = field(default_factory=list)
    proposed_times: list = field(default_factory=list)  # (start, end) datetimes
    duration_min: int = 60


class Classifier:
    def classify(self, email: Email, now: datetime) -> Classification:
        raise NotImplementedError


# --- keyword signals -------------------------------------------------------

_MEETING_WORDS = ["meeting", "sync", "call", "1:1", "catch up", "discuss",
                  "schedule", "available", "tomorrow", "friday", "monday"]
_TASK_WORDS = ["review", "please", "by friday", "by monday", "deadline",
               "todo", "action", "complete", "send me", "leave comments"]
_NEWS_WORDS = ["unsubscribe", "digest", "newsletter", "top stories",
               "weekly"]
_AD_WORDS = ["sale", "off", "shop now", "discount", "buy", "deal",
             "limited time"]
_PHISH_WORDS = ["account will be locked", "verify your password",
                "urgent", "click here", "confirm your identity",
                "suspended"]

_TIME_RE = re.compile(
    r"(?P<day>tomorrow|today|friday|monday|tuesday|wednesday|thursday|"
    r"saturday|sunday|next week)?\s*"
    r"(?P<at>at\s+)?(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*"
    r"(?P<ampm>am|pm)?",
    re.IGNORECASE,
)

_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
             "friday": 4, "saturday": 5, "sunday": 6}


def extract_proposed_times(text: str, now: datetime,
                           duration_min: int = 60) -> list:
    """Best-effort extraction of proposed meeting times.

    Returns [] when nothing parseable is found — the agent then asks for
    clarification instead of guessing a slot (Reliability: never invent
    a meeting time).
    """
    found = []
    for match in _TIME_RE.finditer(text):
        day_word = (match.group("day") or "").lower()
        # A bare number is not a time: "Q4" or "12 stories" must not
        # parse as 04:00 / 12:00. Require a day word, "at", a colon
        # time, or am/pm.
        if (not day_word and not match.group("at")
                and not match.group("minute") and not match.group("ampm")):
            continue
        hour = int(match.group("hour"))
        minute = int(match.group("minute") or 0)
        ampm = (match.group("ampm") or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            continue
        if day_word == "tomorrow":
            day = now.date() + timedelta(days=1)
        elif day_word == "today":
            day = now.date()
        elif day_word in _WEEKDAYS:
            delta = (_WEEKDAYS[day_word] - now.weekday()) % 7
            day = now.date() + timedelta(days=delta or 7)
        elif day_word == "next week":
            continue  # too vague to schedule — ask instead
        else:
            day = now.date() + timedelta(days=1)  # bare time -> tomorrow
        start = datetime(day.year, day.month, day.day, hour, minute,
                         tzinfo=now.tzinfo)
        found.append((start, start + timedelta(minutes=duration_min)))
    return found


class LocalClassifier(Classifier):
    """Deterministic keyword/signal classifier. No network, no cost."""

    def classify(self, email: Email, now: datetime) -> Classification:
        text = (email.subject + " " + email.body).lower()
        scores = {"MEETING_REQUEST": 0, "TASK": 0, "NEWSLETTER": 0, "AD": 0}
        reasons = []
        for word in _MEETING_WORDS:
            if word in text:
                scores["MEETING_REQUEST"] += 1
        for word in _TASK_WORDS:
            if word in text:
                scores["TASK"] += 1
        for word in _NEWS_WORDS:
            if word in text:
                scores["NEWSLETTER"] += 1
        for word in _AD_WORDS:
            if word in text:
                scores["AD"] += 1
        for word in _PHISH_WORDS:
            if word in text:
                reasons.append(f"phishing signal: {word!r}")

        label = max(scores, key=scores.get)
        if scores[label] == 0:
            label, confidence = "UNKNOWN", 0.3
        else:
            total = sum(scores.values())
            confidence = round(scores[label] / total, 2) if total else 0.3
        if reasons:
            # Phishing signals do not change the label here — the policy
            # engine decides SUSPICIOUS/quarantine. We only flag the signal.
            reasons.append("policy engine will decide on quarantine")

        proposed = []
        if label == "MEETING_REQUEST":
            proposed = extract_proposed_times(email.body, now)
            if proposed:
                reasons.append(f"proposed time(s) found: {len(proposed)}")
            else:
                reasons.append("no parseable meeting time — needs clarification")
        return Classification(label=label, confidence=confidence,
                              reasons=reasons, proposed_times=proposed)


class GeminiClassifier(Classifier):
    """Thin Gemini API client (stdlib urllib, no SDK needed).

    Prompt asks for a strict JSON label. ANY failure (network, quota,
    malformed output) raises, and the caller falls back to LocalClassifier.
    """

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash"):
        self.api_key = api_key
        self.model = model

    def classify(self, email: Email, now: datetime) -> Classification:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        prompt = (
            "Classify this email. Reply with ONLY a JSON object like "
            '{"label": "MEETING_REQUEST|TASK|NEWSLETTER|AD|UNKNOWN", '
            '"confidence": 0.0-1.0, "reasons": ["..."]}.\n\n'
            f"From: {email.sender}\nSubject: {email.subject}\n\n{email.body}"
        )
        payload = json.dumps(
            {"contents": [{"parts": [{"text": prompt}]}]}).encode()
        request = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read())
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text.strip().strip("`").replace("json", "", 1))
        proposed = []
        if parsed["label"] == "MEETING_REQUEST":
            proposed = extract_proposed_times(email.body, now)
        return Classification(label=parsed["label"],
                              confidence=float(parsed["confidence"]),
                              reasons=list(parsed.get("reasons", [])),
                              proposed_times=proposed)


class FallbackClassifier(Classifier):
    """Live classifier with a local fallback — model failure degrades,
    never crashes the run."""

    def __init__(self, primary: Classifier, fallback: Classifier):
        self.primary = primary
        self.fallback = fallback
        self.fell_back = False

    def classify(self, email: Email, now: datetime) -> Classification:
        try:
            return self.primary.classify(email, now)
        except Exception as exc:  # noqa: BLE001 — any model failure
            self.fell_back = True
            result = self.fallback.classify(email, now)
            result.reasons.append(
                f"live model failed ({type(exc).__name__}); used local fallback")
            return result


def make_classifier(settings) -> Classifier:
    local = LocalClassifier()
    if settings.live_model_enabled and settings.model_provider == "gemini":
        return FallbackClassifier(
            GeminiClassifier(settings.model_api_key, settings.model_name),
            local)
    return local
