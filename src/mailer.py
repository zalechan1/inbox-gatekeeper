"""Mailer — the agent's only way to affect the outside world.

Every outbound action goes through the policy engine first. The mailer
itself never decides; it executes what policy approved and records it.
Drafting a reply is LOW risk (no external effect). Sending is MEDIUM and
needs an allowlisted sender. Deleting/forwarding are never auto-executed
— those paths do not exist here at all.
"""
from __future__ import annotations

from .mailbox import Mailbox, OutboxMessage
from .policy import Action, PolicyEngine


class Mailer:
    def __init__(self, mailbox: Mailbox, policy: PolicyEngine):
        self.mailbox = mailbox
        self.policy = policy

    def draft_reply(self, email, body: str) -> OutboxMessage:
        """Draft (not send) a reply. Low risk, always allowed."""
        decision = self.policy.evaluate(email, Action.DRAFT_REPLY)
        assert decision.allowed, "drafting must always be allowed"
        return OutboxMessage(
            to=email.sender,
            subject=f"Re: {email.subject}",
            body=body,
            in_reply_to=email.id,
        )

    def send_reply(self, email, body: str) -> PolicyEngine:
        """Send a reply — only if policy approves (allowlisted sender)."""
        decision = self.policy.evaluate(email, Action.SEND_REPLY)
        if not decision.allowed:
            return decision
        self.mailbox.send(OutboxMessage(
            to=email.sender,
            subject=f"Re: {email.subject}",
            body=body,
            in_reply_to=email.id,
        ))
        return decision

    def archive(self, email) -> None:
        decision = self.policy.evaluate(email, Action.ARCHIVE)
        if decision.allowed:
            self.mailbox.archive(email.id)

    def quarantine(self, email, reason: str) -> None:
        self.mailbox.quarantine(email.id, reason)
