"""Gmail adapter — READ-ONLY by construction (Day 2).

Perception goes through the connected Gmail connector CLI
(`hatch_gws_cli gmail +triage / +read`, read commands only). The adapter
implements the Mailbox interface so real mail can flow through the same
classify -> screen -> plan pipeline as the mock fixtures.

What "read-only" means here, exactly:

- The adapter NEVER invokes a mutating Gmail command. There is no code
  path to +send / mark-read / archive / delete in this module.
- Mailbox mutations the agent loop expects (mark_read / archive /
  quarantine / send) are **staged locally in memory** — they are the
  agent's *decisions*, recorded in the run trace, not changes to the
  real account. A human (or a future, separately-approved write path)
  decides whether to act on them.
- No credentials live in this module or the repo: the connector CLI
  holds the OAuth session; this code only shells out to it.

The CLI runner is injectable so unit tests can fake the connector.
"""
from __future__ import annotations

import json
import subprocess

from .mailbox import Attachment, Email, Mailbox, OutboxMessage


def _default_runner(cmd: list, timeout: int = 60) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            f"gmail CLI failed ({proc.returncode}): "
            f"{(proc.stderr or proc.stdout).strip()[:300]}")
    return proc.stdout


class GmailMailbox(Mailbox):
    """Mailbox over the Gmail connector CLI. Read-only toward Gmail."""

    def __init__(self, cli: str = "hatch_gws_cli", max_messages: int = 20,
                 runner=None):
        self._cli = cli
        self._max = max_messages
        self._runner = runner or _default_runner
        self._cache: dict = {}
        self._local_read: set = set()
        self._outbox: list = []
        self._quarantined: list = []
        self._archived: list = []

    # -- CLI plumbing ------------------------------------------------------
    def _cli_json(self, args: list) -> dict:
        try:
            out = self._runner([self._cli, "gmail", *args,
                                "--format", "json"])
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"gmail connector CLI {self._cli!r} not found — is the "
                "Gmail connector connected on this machine?") from exc
        try:
            return json.loads(out)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"gmail CLI returned non-JSON output: {out[:200]!r}") from exc

    def _read_message(self, message_id: str) -> Email:
        payload = self._cli_json(["+read", "--id", message_id])
        sender = payload.get("from") or {}
        if isinstance(sender, dict):
            sender_addr = sender.get("email", "")
        else:  # pragma: no cover — defensive, CLI returns a dict today
            sender_addr = str(sender)
        sent_at = payload.get("message_sent_at") or {}
        attachments = []
        for att in payload.get("attachments", []) or []:
            if isinstance(att, dict):
                attachments.append(Attachment(
                    name=att.get("filename") or att.get("name") or "",
                    # Attachment *text* is not extracted in gmail mode;
                    # the policy engine still scans subject + body.
                    text=""))
        email = Email(
            id=payload.get("id", message_id),
            sender=sender_addr,
            subject=payload.get("subject", ""),
            body=payload.get("body_text", "") or "",
            received_at=sent_at.get("utc", "") or payload.get("date", ""),
            thread_id=payload.get("thread_id", ""),
            attachments=attachments,
        )
        self._cache[email.id] = email
        return email

    # -- Mailbox interface -------------------------------------------------
    def list_unread(self) -> list:
        triage = self._cli_json(["+triage", "--max", str(self._max)])
        emails = []
        for item in triage.get("messages", [])[: self._max]:
            mid = item.get("id")
            if not mid or mid in self._local_read:
                continue
            email = self._cache.get(mid) or self._read_message(mid)
            if email.id not in self._local_read:
                emails.append(email)
        return emails

    def get(self, email_id: str) -> Email | None:
        if email_id in self._cache:
            return self._cache[email_id]
        try:
            return self._read_message(email_id)
        except RuntimeError:
            return None

    # -- Staged-local mutations (NO Gmail writes, ever) --------------------
    def mark_read(self, email_id: str) -> None:
        self._local_read.add(email_id)
        email = self._cache.get(email_id)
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
        # Staged only: recorded as the agent's decision, NOT sent.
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
