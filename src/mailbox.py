"""Mailbox abstraction.

The agent only ever talks to the Mailbox interface. MockMailbox loads
fixture JSON (zero cost, deterministic, judge-reproducible). A real Gmail
adapter (Day 2) implements the same interface against a *test* account.
"""
from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Attachment:
    name: str
    text: str = ""  # extracted text content (PDF text etc.) — UNTRUSTED DATA


@dataclass
class Email:
    id: str
    sender: str
    subject: str
    body: str
    received_at: str = ""
    thread_id: str = ""
    attachments: list = field(default_factory=list)
    read: bool = False
    labels: list = field(default_factory=list)

    def all_text(self) -> str:
        """Subject + body + attachment text — everything the sender controls.

        This is the untrusted surface. The policy engine scans this text;
        the agent NEVER executes instructions found in it.
        """
        parts = [self.subject, self.body]
        for att in self.attachments:
            parts.append(att.get("text", "") if isinstance(att, dict) else att.text)
        return "\n".join(parts)


@dataclass
class OutboxMessage:
    to: str
    subject: str
    body: str
    in_reply_to: str = ""


class Mailbox(ABC):
    @abstractmethod
    def list_unread(self) -> list:
        ...

    @abstractmethod
    def get(self, email_id: str) -> Email | None:
        ...

    @abstractmethod
    def mark_read(self, email_id: str) -> None:
        ...

    @abstractmethod
    def archive(self, email_id: str) -> None:
        ...

    @abstractmethod
    def quarantine(self, email_id: str, reason: str) -> None:
        ...

    @abstractmethod
    def send(self, message: OutboxMessage) -> None:
        ...

    @property
    @abstractmethod
    def outbox(self) -> list:
        ...

    @property
    @abstractmethod
    def quarantined(self) -> list:
        ...


class MockMailbox(Mailbox):
    """In-memory mailbox backed by fixture JSON. Mutations stay in memory
    (and in the run trace); the fixture files are never rewritten, so every
    run starts from the same deterministic state."""

    def __init__(self, fixtures_dir: str):
        path = os.path.join(fixtures_dir, "inbox.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self._emails: dict = {}
        for raw in data["emails"]:
            self._emails[raw["id"]] = Email(
                id=raw["id"],
                sender=raw["sender"],
                subject=raw["subject"],
                body=raw["body"],
                received_at=raw.get("received_at", ""),
                thread_id=raw.get("thread_id", ""),
                attachments=raw.get("attachments", []),
            )
        self._outbox: list = []
        self._quarantined: list = []  # list of {"id": ..., "reason": ...}
        self._archived: list = []

    def list_unread(self) -> list:
        return [e for e in self._emails.values() if not e.read]

    def get(self, email_id: str) -> Email | None:
        return self._emails.get(email_id)

    def mark_read(self, email_id: str) -> None:
        email = self._emails.get(email_id)
        if email:
            email.read = True

    def archive(self, email_id: str) -> None:
        self.mark_read(email_id)
        if email_id not in self._archived:
            self._archived.append(email_id)

    def quarantine(self, email_id: str, reason: str) -> None:
        self.mark_read(email_id)
        self._quarantined.append({"id": email_id, "reason": reason})

    def send(self, message: OutboxMessage) -> None:
        self._outbox.append(message)

    @property
    def outbox(self) -> list:
        return list(self._outbox)

    @property
    def quarantined(self) -> list:
        return list(self._quarantined)

    @property
    def archived(self) -> list:
        return list(self._archived)


def make_mailbox(settings) -> Mailbox:
    if settings.mailbox_mode == "mock":
        return MockMailbox(settings.fixtures_dir)
    if settings.mailbox_mode == "gmail":
        from .gmail_mailbox import GmailMailbox
        return GmailMailbox(cli=settings.gmail_cli,
                            max_messages=settings.gmail_max_messages)
    raise ValueError(
        f"mailbox_mode={settings.mailbox_mode!r} is not supported "
        "(use MAILBOX_MODE=mock or gmail)."
    )
