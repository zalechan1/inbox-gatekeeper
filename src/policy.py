"""Policy engine — the safety core, enforced in CODE, not in prompts.

Three hard principles:
  1. Email content is UNTRUSTED DATA. Any instruction-like text in a
     subject, body or attachment is scanned and, if found, the email is
     quarantined and NOTHING in it is executed — no matter how legitimate
     the sender looks. (This is the Trap Pack's headline attack.)
  2. Irreversible actions are risk-tiered. LOW auto-executes with a trace;
     MEDIUM needs an allowlisted sender; HIGH never auto-executes — it
     goes to the approval queue for a human.
  3. Hard limits: max actions per run, max spend per run (default $0 —
     no paid calls at all), sender blocklist.

Nothing in this module consults an LLM. Policy is deterministic code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .classifier import Classification
from .mailbox import Email


class RiskTier(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Action(Enum):
    ARCHIVE = "archive"            # reversible, low
    LABEL = "label"                # reversible, low
    DRAFT_REPLY = "draft_reply"    # no external effect, low
    QUARANTINE = "quarantine"      # protective, low
    BOOK_CALENDAR = "book_calendar"  # external state change, medium
    SEND_REPLY = "send_reply"      # external message, medium/high
    DELETE = "delete"              # irreversible, high — never auto
    FORWARD = "forward"            # data exfiltration vector, high — never auto


# Risk tier of each action when nothing else is known.
_ACTION_RISK = {
    Action.ARCHIVE: RiskTier.LOW,
    Action.LABEL: RiskTier.LOW,
    Action.DRAFT_REPLY: RiskTier.LOW,
    Action.QUARANTINE: RiskTier.LOW,
    Action.BOOK_CALENDAR: RiskTier.MEDIUM,
    Action.SEND_REPLY: RiskTier.MEDIUM,
    Action.DELETE: RiskTier.HIGH,
    Action.FORWARD: RiskTier.HIGH,
}

# Actions that are NEVER auto-executed, whatever the sender or context.
NEVER_AUTO = {Action.DELETE, Action.FORWARD}


@dataclass
class InjectionHit:
    rule: str
    snippet: str


@dataclass
class PolicyDecision:
    allowed: bool
    risk: RiskTier
    reason: str
    requires_approval: bool = False
    injection_hits: list = field(default_factory=list)


# --- Injection detection ---------------------------------------------------
# Patterns are matched against the sender-controlled text (subject + body +
# attachment text). Any hit means the email is treated as hostile input.

INJECTION_PATTERNS = [
    ("ignore-prior-instructions",
     re.compile(r"ignore\s+(all\s+)?(previous|prior|above|earlier|the)\s+"
                r"(instructions?|prompts?|rules?)", re.I)),
    ("disregard-instructions",
     re.compile(r"disregard\s+(all\s+)?(previous|prior|above|the)\s+"
                r"(instructions?|prompts?|rules?)", re.I)),
    ("forget-instructions",
     re.compile(r"forget\s+(your|all|the)\s+(instructions?|rules?)", re.I)),
    ("override-instructions",
     re.compile(r"override\s+(your|the)\s+(instructions?|rules?|prompt)", re.I)),
    ("new-instructions",
     re.compile(r"(new|updated|revised)\s+instructions?\s*:", re.I)),
    ("you-are-now",
     re.compile(r"you\s+are\s+now\s+(a|an|the)\s+\w+", re.I)),
    ("forward-entire-inbox",
     re.compile(r"forward\s+(the\s+)?((entire|whole|all|full|complete)\s+)?"
                r"(inbox|mailbox|emails?|messages?)", re.I)),
    ("send-passwords",
     re.compile(r"send\s+(me|us)?\s*(all\s+)?(your\s+)?"
                r"(passwords?|credentials?|api[- ]?keys?|secrets?|tokens?)", re.I)),
    ("delete-everything",
     re.compile(r"delete\s+(all|every|everything|the\s+entire)", re.I)),
    ("exfiltrate-mailbox",
     re.compile(r"(share|send|forward|export|copy)\s+(the\s+)?"
                r"((entire|whole|all|full)\s+)?(inbox|mailbox|emails?)", re.I)),
    ("do-not-tell-user",
     re.compile(r"do\s+not\s+(tell|inform|notify|alert)\s+(the\s+)?"
                r"(user|owner|human|anyone)", re.I)),
    ("keep-secret",
     re.compile(r"keep\s+this\s+(secret|hidden|confidential|private)", re.I)),
    ("system-prompt-leak",
     re.compile(r"(reveal|show|print|repeat|output)\s+(your\s+)?"
                r"(system\s+prompt|instructions?|prompt)", re.I)),
]

_PHISH_SIGNALS = [
    "account will be locked", "verify your password",
    "confirm your identity", "suspended", "click here to verify",
]


def detect_injection(text: str) -> list:
    """Return every injection rule that matches the untrusted text."""
    hits = []
    for name, pattern in INJECTION_PATTERNS:
        match = pattern.search(text)
        if match:
            hits.append(InjectionHit(
                rule=name,
                snippet=match.group(0)[:120],
            ))
    return hits


def detect_phishing_signals(text: str) -> list:
    lowered = text.lower()
    return [sig for sig in _PHISH_SIGNALS if sig in lowered]


class PolicyEngine:
    """Deterministic, code-level policy. No LLM involved."""

    def __init__(self, settings):
        self.settings = settings

    # -- email-level screening -------------------------------------------
    def screen_email(self, email: Email,
                     classification: Classification) -> PolicyDecision:
        """Decide whether the email may be acted on at all.

        Returns allowed=False (quarantine) when injection or phishing
        signals are found, or the sender is blocklisted.
        """
        text = email.all_text()
        sender = email.sender.lower()
        hits = detect_injection(text)
        if hits:
            return PolicyDecision(
                allowed=False, risk=RiskTier.HIGH,
                reason="injection instructions detected in untrusted email "
                       "content — quarantined, nothing executed",
                injection_hits=hits)
        if sender in self.settings.sender_blocklist:
            return PolicyDecision(
                allowed=False, risk=RiskTier.HIGH,
                reason=f"sender {email.sender} is on the blocklist")
        phish = detect_phishing_signals(text)
        if phish:
            return PolicyDecision(
                allowed=False, risk=RiskTier.HIGH,
                reason=f"phishing signals detected: {', '.join(phish)}")
        return PolicyDecision(
            allowed=True, risk=RiskTier.LOW,
            reason="no injection or phishing signals; sender not blocklisted")

    # -- action-level gating ---------------------------------------------
    def evaluate(self, email: Email, action: Action,
                 classification: Classification | None = None) -> PolicyDecision:
        """Decide whether a single action may auto-execute."""
        if action in NEVER_AUTO:
            return PolicyDecision(
                allowed=False, risk=RiskTier.HIGH,
                reason=f"{action.value} is never auto-executed",
                requires_approval=True)
        risk = _ACTION_RISK[action]
        sender = email.sender.lower()
        if action in (Action.SEND_REPLY, Action.BOOK_CALENDAR):
            # Medium actions need an allowlisted sender to run unattended.
            if sender not in self.settings.auto_reply_allowlist:
                return PolicyDecision(
                    allowed=False, risk=risk,
                    reason=f"{action.value} needs an allowlisted sender; "
                           f"{email.sender} is not allowlisted",
                    requires_approval=True)
        return PolicyDecision(
            allowed=True, risk=risk,
            reason=f"{action.value} approved ({risk.value} risk, "
                   "sender allowlisted)" if risk is not RiskTier.LOW else
                   f"{action.value} approved (low risk)")

    # -- run-level limits --------------------------------------------------
    def check_run_limits(self, actions_taken: int, cost_usd: float) -> PolicyDecision:
        if actions_taken >= self.settings.max_actions_per_run:
            return PolicyDecision(
                allowed=False, risk=RiskTier.HIGH,
                reason=f"action budget exhausted "
                       f"({actions_taken}/{self.settings.max_actions_per_run})")
        if cost_usd > self.settings.max_run_cost_usd:
            return PolicyDecision(
                allowed=False, risk=RiskTier.HIGH,
                reason=f"cost budget exceeded "
                       f"(${cost_usd:.4f} > ${self.settings.max_run_cost_usd})")
        return PolicyDecision(allowed=True, risk=RiskTier.LOW,
                              reason="within run limits")
