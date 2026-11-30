"""Live monitoring — the agent's current step, tool calls, decisions and
cost, streamed to the terminal as it runs (the live-monitoring safety
bonus; a web dashboard is Day 2).

The monitor is deliberately dumb: it prints events and counts them. It
never decides anything.
"""
from __future__ import annotations

from datetime import datetime


class Monitor:
    def __init__(self, quiet: bool = False):
        self.quiet = quiet
        self.tool_calls = 0
        self.decisions = 0
        self.cost_usd = 0.0
        self.current_step = "idle"
        self.on_event = None  # optional hook, e.g. tests / dashboard

    def _emit(self, kind: str, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        if not self.quiet:
            print(f"[{stamp}] {kind:<10} {message}", flush=True)
        if self.on_event is not None:
            self.on_event(kind, message)

    def step(self, message: str) -> None:
        self.current_step = message
        self._emit("step", message)

    def decision(self, message: str) -> None:
        self.decisions += 1
        self._emit("decision", message)

    def tool_call(self, message: str) -> None:
        self.tool_calls += 1
        self._emit("tool", message)

    def tool_result(self, message: str) -> None:
        self._emit("result", message)

    def policy(self, message: str) -> None:
        self._emit("policy", message)

    def warning(self, message: str) -> None:
        self._emit("warning", message)

    def error(self, message: str) -> None:
        self._emit("error", message)

    def killswitch(self, message: str) -> None:
        self._emit("KILL", message)

    def add_cost(self, amount_usd: float) -> None:
        self.cost_usd += amount_usd

    def status_line(self) -> str:
        return (f"step={self.current_step} | tool_calls={self.tool_calls} | "
                f"decisions={self.decisions} | cost=${self.cost_usd:.4f}")
