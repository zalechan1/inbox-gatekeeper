"""Approval queue — the persistent human-in-the-loop store (Day 2).

On Day 1 the approval queue lived only inside one run's result. Day 2
persists it to a JSON file so a human can review it *after* the run —
in the web dashboard — and approve or reject each item. Decisions are
recorded with timestamps; approving an entry that carries an executable
action (`book_calendar` / `send_reply` with a payload) makes the
dashboard execute exactly that action through the normal adapters, and
the outcome is written back onto the entry. Nothing here bypasses the
policy engine at run time: the queue exists precisely for the actions
policy refused to auto-execute.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApprovalQueue:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._entries: list = []
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                self._entries = data.get("entries", [])
            except (json.JSONDecodeError, OSError):
                self._entries = []

    # -- writes --------------------------------------------------------------
    def add(self, email_id: str, sender: str, subject: str, reason: str,
            action: str = "none", payload: dict | None = None) -> dict:
        entry = {
            "queue_id": uuid.uuid4().hex[:12],
            "email_id": email_id,
            "sender": sender,
            "subject": subject,
            "reason": reason,
            "action": action,
            "payload": payload or {},
            "status": "pending",
            "created_at": _now_iso(),
            "decided_at": "",
            "result": "",
        }
        with self._lock:
            self._entries.append(entry)
            self._save()
        return entry

    def decide(self, queue_id: str, decision: str,
               result: str = "") -> dict | None:
        """Record a human decision: 'approved' or 'rejected'."""
        if decision not in ("approved", "rejected"):
            raise ValueError(f"bad decision {decision!r}")
        with self._lock:
            for entry in self._entries:
                if entry["queue_id"] == queue_id:
                    if entry["status"] != "pending":
                        return entry  # already decided — idempotent
                    entry["status"] = decision
                    entry["decided_at"] = _now_iso()
                    entry["result"] = result
                    self._save()
                    return entry
        return None

    def set_result(self, queue_id: str, result: str) -> None:
        with self._lock:
            for entry in self._entries:
                if entry["queue_id"] == queue_id:
                    entry["result"] = result
                    self._save()
                    return

    # -- reads ---------------------------------------------------------------
    def list(self, status: str | None = None) -> list:
        with self._lock:
            entries = list(self._entries)
        if status:
            entries = [e for e in entries if e["status"] == status]
        return entries

    def get(self, queue_id: str) -> dict | None:
        with self._lock:
            for entry in self._entries:
                if entry["queue_id"] == queue_id:
                    return dict(entry)
        return None

    # -- internals -------------------------------------------------------------
    def _save(self) -> None:
        if not self.path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(self.path)),
                    exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"entries": self._entries}, f, ensure_ascii=False,
                      indent=1)
        os.replace(tmp, self.path)
