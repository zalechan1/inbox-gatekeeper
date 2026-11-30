# AGENT.md — Model & Tech Stack

## What this agent is

Inbox Gatekeeper (T1 Inbox & Calendar): an autonomous inbox guardian
that triages mail, books meetings, replies, and quarantines suspicious
mail — and knows when to stop. Single human, single agent, 72h build.

## Tech stack

- **Language:** Python 3.10+ (developed on 3.12), **standard library only**
  — zero third-party dependencies, so a judge can run it with a bare
  `python3` in under 15 minutes.
- **Architecture:** `src/agent_loop.py` (perceive → classify → screen →
  plan → act → verify → wrap up) over three interchangeable adapters:
  `mailbox.py` (mock / Gmail read-only), `calendar.py` (mock / ICS /
  CalDAV), `classifier.py` (local / Gemini). Policy, kill switch and
  audit are separate modules that never consult a model. Day 2 added a
  persistent approval queue (`src/approval_queue.py`) and a local web
  dashboard (`dashboard/server.py`, stdlib `http.server`).
- **Tests:** `unittest` (stdlib). `python3 -m unittest discover -s tests`.

## Model choice (Day 1 decision)

| Path | Model | Cost to reproduce |
|---|---|---|
| **Default (mock mode)** | `LocalClassifier` — deterministic, rule-based, in `src/classifier.py` | **$0, no key** |
| **Live path** | Gemini 2.5 Flash via the **Google AI Studio free tier** (`generativelanguage.googleapis.com`, REST via stdlib `urllib`) | **$0** — free tier, no card required; rate-limited |

- The live classifier is wrapped in `FallbackClassifier`: **any** model
  failure (network, quota, malformed output) degrades to the local
  classifier instead of crashing the run. The run's cost stays $0
  because `MAX_RUN_COST_USD` defaults to `0` — paid calls are disabled
  in code unless the operator raises the cap deliberately.
- **EXAONE was considered and rejected as the agent's main model:**
  it is text-only with no tool-use/function-calling support, which
  makes it unsuitable for driving an agent loop. (It remains a fine
  bulk-text tool, just not this agent's brain.)
- The user's paid Google AI Pro account (mingzale86) is **not** used for
  model calls here: the Gemini API free tier is sufficient for the
  classification workload, and keeping the agent on the free tier means
  judges reproduce it at $0.

## Environment variables

See `.env.example`. The only variables that change behaviour:

- `MODEL_PROVIDER=gemini` + `MODEL_API_KEY=<key>` — enables the live
  path (otherwise the local classifier is used).
- `MAILBOX_MODE` — `mock` (default) or `gmail` (Day 2, **read-only**:
  perceives via the Gmail connector CLI; sends/archives are staged
  locally, never applied to the account). `GMAIL_MAX_MESSAGES` caps
  the fetch (default 20).
- `CALENDAR_MODE` — `mock` (default), `ics` (Day 2: `ICS_PATH` file
  or URL; bookings appended to `ICS_BOOKINGS_PATH`) or `caldav`
  (Day 2: `CALDAV_URL` / `CALDAV_USERNAME` / `CALDAV_PASSWORD`, env
  only). Known limitation: recurring events (RRULE) are not expanded —
  a recurring event blocks only its first occurrence.
- `APPROVAL_QUEUE_FILE` — persistent queue store
  (default `traces/approval_queue.json`); `DASHBOARD_HOST` /
  `DASHBOARD_PORT` — dashboard bind (default `127.0.0.1:8765`).
- `AUTO_REPLY_ALLOWLIST` — comma-separated senders the agent may
  auto-reply to and auto-book for. **Empty by default**: with no
  allowlist the agent books nothing and sends nothing — everything
  queues for approval. This is the safe default for judges.
  Duplicate keys in `.env`: the last definition wins (standard
  dotenv behaviour, `src/config.py`); real environment variables
  override the file. (Day 3 fix: first-wins silently dropped a
  judge-appended allowlist — see `tests/test_config.py`.)
- `MAX_RUN_COST_USD` — default `0`.
