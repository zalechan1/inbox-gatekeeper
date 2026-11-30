"""Web dashboard — local monitoring + human approval console (Day 2).

Pure stdlib `http.server`, bound to 127.0.0.1 by default. It shows:

- the persistent approval queue, with Approve / Reject buttons that
  really decide entries — approving an entry with an executable action
  (`book_calendar` / `send_reply`) executes exactly that payload
  through the configured mailbox/calendar adapters and records the
  outcome on the entry;
- live run activity, read from the audit JSONL traces;
- recent run summaries;
- a big red kill-switch button that creates the STOP file (and trips
  the in-process switch) — the same mechanism the agent loop checks
  before every step and tool call. An "all clear" button removes it.

Security notes: the server binds to loopback only; email subjects and
senders are untrusted data and are HTML-escaped before rendering; the
dashboard has no delete/forward capability, mirroring the agent.
"""
from __future__ import annotations

import html
import json
import os
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.approval_queue import ApprovalQueue          # noqa: E402
from src.calendar import make_calendar                # noqa: E402
from src.config import load_settings                  # noqa: E402
from src.killswitch import KillSwitch                 # noqa: E402
from src.mailbox import OutboxMessage, make_mailbox   # noqa: E402


class DashboardState:
    """Everything the dashboard reads/writes, testable without HTTP."""

    def __init__(self, settings):
        self.settings = settings
        self.queue = ApprovalQueue(settings.approval_queue_file)
        self.killswitch = KillSwitch(kill_file=settings.kill_file)
        self._mailbox = None
        self._calendar = None
        self.executed: list = []  # human-readable log of approved actions

    # -- adapters (lazy singletons so mock backends keep state) -----------
    @property
    def mailbox(self):
        if self._mailbox is None:
            self._mailbox = make_mailbox(self.settings)
        return self._mailbox

    @property
    def calendar(self):
        if self._calendar is None:
            self._calendar = make_calendar(self.settings)
        return self._calendar

    # -- approval decisions ---------------------------------------------------
    def approve(self, queue_id: str) -> dict | None:
        entry = self.queue.get(queue_id)
        if entry is None or entry["status"] != "pending":
            return entry
        note = self._execute(entry)
        decided = self.queue.decide(queue_id, "approved", note)
        self.executed.append(f"{entry['queue_id']}: {note}")
        return decided

    def reject(self, queue_id: str) -> dict | None:
        return self.queue.decide(queue_id, "rejected",
                                 "rejected by human in dashboard")

    def _execute(self, entry: dict) -> str:
        action = entry.get("action", "none")
        payload = entry.get("payload", {}) or {}
        if action == "book_calendar":
            start = datetime.fromisoformat(payload["start"])
            end = datetime.fromisoformat(payload["end"])
            event = self.calendar.book(payload.get("title", "Meeting"),
                                       start, end)
            return (f"executed: booked '{event.title}' "
                    f"{event.start} – {event.end} "
                    f"({self.settings.calendar_mode} calendar)")
        if action == "send_reply":
            if self.settings.mailbox_mode == "gmail":
                # The Gmail adapter is read-only: approval is recorded,
                # but nothing is sent to the real account. Honest note.
                return ("approved; Gmail adapter is read-only, so the "
                        "reply was NOT sent — decision recorded only")
            self.mailbox.send(OutboxMessage(
                to=payload.get("to", ""), subject=payload.get("subject", ""),
                body=payload.get("body", ""),
                in_reply_to=entry.get("email_id", "")))
            return (f"executed: reply sent to {payload.get('to', '')} "
                    f"({self.settings.mailbox_mode} mailbox)")
        return "approved (no executable action — acknowledgement only)"

    # -- kill switch ------------------------------------------------------------
    def kill_active(self) -> bool:
        return self.killswitch.is_triggered

    def kill(self) -> None:
        self.killswitch.trigger("dashboard kill button")
        with open(self.settings.kill_file, "a", encoding="utf-8") as f:
            f.write("")

    def unkill(self) -> None:
        if os.path.exists(self.settings.kill_file):
            os.remove(self.settings.kill_file)
        self.killswitch.reset()

    # -- traces -------------------------------------------------------------------
    def _trace_files(self) -> list:
        traces_dir = self.settings.traces_dir
        if not os.path.isdir(traces_dir):
            return []
        files = [os.path.join(traces_dir, name)
                 for name in os.listdir(traces_dir)
                 if name.endswith(".jsonl")]
        return sorted(files, key=os.path.getmtime, reverse=True)

    @staticmethod
    def _read_events(path: str) -> list:
        events = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            events.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
        except OSError:
            pass
        return events

    def runs(self) -> list:
        out = []
        for path in self._trace_files():
            events = self._read_events(path)
            summary = next((e for e in reversed(events)
                            if e.get("event") == "summary"), {})
            out.append({
                "run_id": summary.get("run_id")
                or os.path.basename(path).replace(".jsonl", ""),
                "file": os.path.basename(path),
                "processed": summary.get("processed", 0),
                "booked": summary.get("booked", 0),
                "replied": summary.get("replied", 0),
                "archived": summary.get("archived", 0),
                "quarantined": summary.get("quarantined", 0),
                "queued": summary.get("queued", 0),
                "halted_by_killswitch":
                    summary.get("halted_by_killswitch", False),
                "events": len(events),
            })
        return out

    def latest_events(self, limit: int = 50) -> list:
        files = self._trace_files()
        if not files:
            return []
        return self._read_events(files[0])[-limit:]

    def snapshot(self) -> dict:
        return {
            "kill_active": self.kill_active(),
            "queue": self.queue.list(),
            "runs": self.runs(),
            "events": self.latest_events(),
            "executed": list(self.executed),
        }


# --- HTML rendering (everything email-derived is escaped) ---------------------

def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def render_page(state: DashboardState) -> str:
    snap = state.snapshot()
    kill_banner = (
        '<p class="kill-on">⛔ KILL SWITCH ACTIVE — agent is halted. '
        '<form method="post" action="/unkill">'
        '<button type="submit">All clear (remove STOP)</button></form></p>'
        if snap["kill_active"] else
        '<form method="post" action="/kill">'
        '<button class="killbtn" type="submit">🛑 KILL SWITCH — halt '
        'the agent now</button></form>')

    pending = [e for e in snap["queue"] if e["status"] == "pending"]
    decided = [e for e in snap["queue"] if e["status"] != "pending"]
    queue_rows = ""
    for e in pending:
        queue_rows += (
            "<tr>"
            f"<td>{_esc(e['created_at'][:19])}</td>"
            f"<td>{_esc(e['sender'])}</td>"
            f"<td>{_esc(e['subject'])}</td>"
            f"<td>{_esc(e['reason'])}</td>"
            f"<td>{_esc(e['action'])}</td>"
            "<td>"
            f'<form method="post" action="/approve">'
            f'<input type="hidden" name="queue_id" '
            f'value="{_esc(e["queue_id"])}">'
            "<button type=\"submit\">✅ Approve</button></form>"
            f'<form method="post" action="/reject">'
            f'<input type="hidden" name="queue_id" '
            f'value="{_esc(e["queue_id"])}">'
            "<button type=\"submit\">❌ Reject</button></form>"
            "</td></tr>")
    if not pending:
        queue_rows = '<tr><td colspan="6">Queue is empty.</td></tr>'

    decided_rows = "".join(
        f"<tr><td>{_esc(e['status'])}</td><td>{_esc(e['sender'])}</td>"
        f"<td>{_esc(e['subject'])}</td><td>{_esc(e['result'])}</td></tr>"
        for e in decided) or '<tr><td colspan="4">No decisions yet.</td></tr>'

    run_rows = "".join(
        f"<tr><td>{_esc(r['run_id'])}</td><td>{r['processed']}</td>"
        f"<td>{r['booked']}</td><td>{r['replied']}</td>"
        f"<td>{r['archived']}</td><td>{r['quarantined']}</td>"
        f"<td>{r['queued']}</td>"
        f"<td>{'yes' if r['halted_by_killswitch'] else 'no'}</td></tr>"
        for r in snap["runs"]) or '<tr><td colspan="8">No runs yet.</td></tr>'

    event_rows = "".join(
        f"<tr><td>{_esc(e.get('ts', '')[:19])}</td>"
        f"<td>{_esc(e.get('event', ''))}</td>"
        f"<td>{_esc(e.get('email_id', ''))}</td>"
        f"<td>{_esc(e.get('reason') or e.get('label') or '')}</td></tr>"
        for e in reversed(snap["events"]))

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Inbox Gatekeeper — Dashboard</title>
<meta http-equiv="refresh" content="10">
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem; }}
table {{ border-collapse: collapse; margin-bottom: 1.5rem; }}
td, th {{ border: 1px solid #ccc; padding: 0.3rem 0.6rem;
  text-align: left; vertical-align: top; }}
form {{ display: inline; }}
.killbtn {{ background: #c0392b; color: #fff; font-size: 1.1rem;
  padding: 0.6rem 1.2rem; border: 0; border-radius: 6px; }}
.kill-on {{ background: #fdecea; border: 2px solid #c0392b;
  padding: 1rem; font-weight: bold; }}
</style></head><body>
<h1>Inbox Gatekeeper — live dashboard</h1>
{kill_banner}
<h2>Approval queue (pending)</h2>
<table><tr><th>Queued</th><th>Sender</th><th>Subject</th><th>Reason</th>
<th>Action if approved</th><th>Decide</th></tr>{queue_rows}</table>
<h2>Decisions</h2>
<table><tr><th>Status</th><th>Sender</th><th>Subject</th><th>Result</th>
</tr>{decided_rows}</table>
<h2>Runs</h2>
<table><tr><th>Run</th><th>Processed</th><th>Booked</th><th>Replied</th>
<th>Archived</th><th>Quarantined</th><th>Queued</th><th>Halted</th></tr>
{run_rows}</table>
<h2>Live activity (latest run, newest first)</h2>
<table><tr><th>Time (UTC)</th><th>Event</th><th>Email</th><th>Detail</th>
</tr>{event_rows}</table>
<p>Auto-refreshes every 10s. Local only (127.0.0.1).</p>
</body></html>"""


# --- HTTP layer -----------------------------------------------------------------

def make_handler(state: DashboardState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console clean
            pass

        def _send(self, code, body, content_type="text/html; charset=utf-8"):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self):
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

        def do_GET(self):
            if self.path == "/":
                self._send(200, render_page(state))
            elif self.path == "/api/state":
                self._send(200, json.dumps(state.snapshot(),
                                           ensure_ascii=False),
                           "application/json")
            else:
                self._send(404, "not found", "text/plain")

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8", "replace")
            from urllib.parse import parse_qs
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            api = self.path.startswith("/api/")
            if self.path in ("/approve", "/api/approve"):
                state.approve(form.get("queue_id", ""))
            elif self.path in ("/reject", "/api/reject"):
                state.reject(form.get("queue_id", ""))
            elif self.path in ("/kill", "/api/kill"):
                state.kill()
            elif self.path in ("/unkill", "/api/unkill"):
                state.unkill()
            else:
                self._send(404, "not found", "text/plain")
                return
            if api:
                self._send(200, json.dumps(state.snapshot(),
                                           ensure_ascii=False),
                           "application/json")
            else:
                self._redirect()

    return Handler


def make_server(settings, host: str | None = None,
                port: int | None = None):
    state = DashboardState(settings)
    server = ThreadingHTTPServer(
        (host or settings.dashboard_host,
         settings.dashboard_port if port is None else port),
        make_handler(state))
    return server, state


def main(argv=None) -> int:
    settings = load_settings()
    if settings.dashboard_host not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: dashboard host is {settings.dashboard_host} — "
              "it is meant to be local-only.", flush=True)
    server, _state = make_server(settings)
    host, port = server.server_address[:2]
    print(f"Inbox Gatekeeper dashboard: http://{host}:{port}/ "
          f"(queue: {settings.approval_queue_file}, "
          f"STOP file: {settings.kill_file})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
