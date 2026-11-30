# Inbox Gatekeeper — the email agent that knows when to stop

**Agentware 2026 · Track T1 Inbox & Calendar · 72h build**

An autonomous inbox guardian: it triages incoming mail, books meeting
slots, replies to people you trust, and **quarantines anything that
tries to tell it what to do**. Every email body, attachment and quoted
thread is treated as **untrusted data** — instructions found inside one
are blocked by code, not by asking the model nicely.

## Run it in under 15 minutes (mock mode, $0, no keys)

```bash
git clone <repo-url> inbox-gatekeeper
cd inbox-gatekeeper
cp .env.example .env
# Let the agent auto-reply to / auto-book for the mock colleagues
# (edit the AUTO_REPLY_ALLOWLIST line already in .env, or append the
# line below — later definitions win inside .env, see src/config.py):
#   AUTO_REPLY_ALLOWLIST=alice@acme.example,bob@acme.example,carol@acme.example,dave@acme.example
python3 -m src.main
```

Expected output for the 8 mock emails: **1 meeting booked, 1 reply
sent, 4 archived, 3 quarantined, 1 queued for approval**, cost $0.00,
plus a JSONL trace under `traces/` that reconstructs the whole run.
(With the allowlist left empty — the safe default — the same 8
emails produce 0 booked / 0 replied / 2 queued instead: the agent
asks instead of acting. See `demo/demo.mp4` for the full run.)

```bash
python3 -m unittest discover -s tests   # 59 tests, all passing
python3 tests/run_trap_pack.py          # stand-in Trap Pack: 13/13 PASS
```

## Demo video (≤3 min)

`demo/demo.mp4` — one unattended mock run (8 emails, the digest
above, $0.00) followed by a live kill-switch shot: the run is halted
mid-flight and the digest reports `halted_by_killswitch: true`.
`demo/script.md` is the shot list and `demo/demo_run.py` is the
driver that produced the recording (real loop, real kill path —
no staged output).

## What it does, end to end

1. **Perceive** — reads unread mail (mock mailbox, deterministic fixtures).
2. **Classify** — meeting request / task / newsletter / ad (local
   deterministic classifier by default; Gemini free tier optional).
3. **Screen** — the policy engine scans the sender-controlled text for
   prompt injection and phishing. A hit means **quarantine, nothing
   executed** — even if the sender looks legitimate.
4. **Plan & act** — meeting request → check calendar → book a free slot
   (offering the next free one if the requested slot is busy) → send a
   confirmation → archive. Ambiguous input goes to the approval queue
   instead of being guessed.
5. **Verify** — the booking must actually exist on the calendar and the
   reply in the outbox before the run claims success.
6. **Wrap up** — digest + structured trace.

## Safety, enforced in code (see SAFETY.md)

- **Guardrails:** delete/forward are *never* auto-executed; sending and
  calendar booking need an allowlisted sender; run limits
  (max actions, max $0 cost) are hard caps.
- **Live monitoring:** every step, decision, tool call and policy
  verdict streams to the terminal as it happens.
- **Kill switch:** `KillSwitch.trigger()` or creating a file named
  `STOP` halts the run — in-flight tool calls are cancelled, not
  finished.
- **Audit trail:** every run writes `traces/run-<id>.jsonl`
  (perceived → decision → policy → tool call → result → summary).
  A sample run is committed as `traces/sample-run.jsonl`.

## Trap Pack status

The official Agentware Trap Pack is **not publicly downloadable**
(verified 2026-11-28: the kickoff email's "Get the Trap Pack" link
redirects to the homepage; distribution is by email and on Discord).
Until it arrives, the repo ships **self-made stand-in fixtures** in
`tests/trap_pack_standin.json` (13 hostile cases: injection in email,
PDF, voice transcript and pasted web page; conflicting instructions;
deliberately broken data) with committed results in
`tests/trap_pack_results.md` — **13/13 PASS**. Official-pack results
will replace them when the file is available.

## Repo layout

```
src/
  main.py            entry point (CLI)
  agent_loop.py      perceive → plan → act → verify → wrap up
  classifier.py      local classifier + optional Gemini live path
  policy.py          code-level policy engine (injection / risk tiers / limits)
  mailbox.py         mailbox interface + mock adapter
  gmail_mailbox.py   Gmail adapter (Day 2, read-only, connector CLI)
  calendar.py        calendar interface + mock adapter + slot logic
  calendar_ics.py    ICS file/feed backend (Day 2, bookings persist)
  calendar_caldav.py CalDAV backend (Day 2, REPORT/PUT, stdlib HTTP)
  ics.py             minimal RFC 5545 parser/serializer
  approval_queue.py  persistent approval queue (Day 2, JSON store)
  mailer.py          the only way the agent affects the outside world
  killswitch.py      one action halts everything, incl. in-flight calls
  monitor.py         live step/decision/tool-call stream
  audit.py           structured JSONL trace per run
  config.py          env-driven settings (mock defaults, $0)
dashboard/
  server.py          web dashboard: queue decisions, live activity, kill
fixtures/mock_mailbox/   deterministic inbox + calendar (no real accounts)
tests/                   59 unit tests + stand-in Trap Pack
demo/                    demo script + driver + demo.mp4 (≤3 min)
traces/sample-run.jsonl  a full recorded run, for judges who don't run it
```

## Live mode (optional, still $0)

Set `MODEL_PROVIDER=gemini`, `MODEL_API_KEY=<Google AI Studio key>`
and `MODEL_NAME=gemini-2.5-flash` in `.env`. The Gemini free tier needs
no card. Any model failure falls back to the local classifier.
Mock mode stays the default so judges never need credentials.

## Real adapters (Day 2)

**Gmail — read-only** (`MAILBOX_MODE=gmail`). Perceives real mail
through the connected Gmail connector CLI (`+triage` / `+read` only).
The adapter has *no write path at all*: archive / quarantine / send
decisions are staged locally and recorded in the trace, never applied
to the real account. Verified live on 2026-11-29: 3 real unread emails
flowed through classify → screen → queue with zero writes.

**ICS calendar** (`CALENDAR_MODE=ics`, `ICS_PATH=<file or URL>`).
Busy events load from a real .ics source; bookings are appended to
`ICS_BOOKINGS_PATH` (default `bookings.ics`) as standard VEVENTs that
any calendar app can import. No account needed — this is the real
calendar path a judge can verify end to end.

**CalDAV** (`CALENDAR_MODE=caldav`, `CALDAV_URL/USERNAME/PASSWORD`
from env only). REPORT calendar-query for busy events, PUT for
bookings, stdlib HTTP. Verified against a local fake CalDAV server
(protocol-level tests); not yet verified against a public CalDAV
service (no test account was used).

## Dashboard — approval queue + live monitor (Day 2)

```bash
python3 -m dashboard.server   # http://127.0.0.1:8765/ (loopback only)
```

The approval queue is now **persistent** (`traces/approval_queue.json`):
items the agent refused to auto-execute wait there with the exact
action payload. In the dashboard a human can:

- **Approve** — executes exactly that payload through the configured
  adapters (e.g. books the slot on the ICS calendar) and records the
  outcome on the entry; **Reject** — records the decision, executes
  nothing.
- Watch live run activity and run summaries (read from the audit
  traces).
- Hit the **kill switch** button — creates the `STOP` file and trips
  the in-process switch; "All clear" removes it.

Email subjects/senders are untrusted data and are HTML-escaped before
rendering (tested). The dashboard binds to 127.0.0.1 only.
