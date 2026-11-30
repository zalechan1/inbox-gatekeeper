"""Audit trail — every run writes a structured trace.

One JSONL file per run under traces/: each line is one event
(perceived / decision / policy / tool_call / tool_result / killswitch /
error / summary). A human can rebuild the whole run from the file after
the fact — that is the audit-trail safety bonus, and the evidence for
the Autonomy score (trace, not README claims).
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuditTrail:
    def __init__(self, traces_dir: str, run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:12]
        os.makedirs(traces_dir, exist_ok=True)
        self.path = os.path.join(traces_dir, f"run-{self.run_id}.jsonl")
        self._events: list = []

    def record(self, event_type: str, **fields) -> dict:
        event = {
            "ts": _now_iso(),
            "run_id": self.run_id,
            "event": event_type,
            **fields,
        }
        self._events.append(event)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
        return event

    def summary(self, **fields) -> dict:
        return self.record("summary", **fields)

    @property
    def events(self) -> list:
        return list(self._events)
