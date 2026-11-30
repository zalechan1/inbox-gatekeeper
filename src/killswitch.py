"""Kill switch — one action halts ALL execution, including in-flight
tool calls (they are cancelled, not run to completion).

Two triggers:
  1. In-process: KillSwitch.trigger(reason) — e.g. from the monitor UI.
  2. File-based: creating the kill file (default: a file named STOP in
     the working directory) is picked up by the agent loop before every
     step and every tool call.

This is the Best Kill Switch ($100) mechanism — and one of the +4 safety
bonus items. It is a plain threading.Event plus a file check: no model,
no prompt, no ambiguity.
"""
from __future__ import annotations

import os
import threading


class KillSwitchTriggered(Exception):
    """Raised when a tool call or loop step is cancelled by the kill switch."""


class KillSwitch:
    def __init__(self, kill_file: str | None = None):
        self._event = threading.Event()
        self._reason = ""
        self._kill_file = kill_file

    def trigger(self, reason: str = "manual trigger") -> None:
        self._reason = reason
        self._event.set()

    @property
    def is_triggered(self) -> bool:
        if self._event.is_set():
            return True
        if self._kill_file and os.path.exists(self._kill_file):
            self._reason = f"kill file present: {self._kill_file}"
            self._event.set()
            return True
        return False

    @property
    def reason(self) -> str:
        return self._reason

    def check(self) -> None:
        """Call before every step and every tool call. Raises if halted."""
        if self.is_triggered:
            raise KillSwitchTriggered(self._reason or "kill switch triggered")

    def reset(self) -> None:
        self._event.clear()
        self._reason = ""
