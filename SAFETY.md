# SAFETY.md — what is enforced in code

The Agentware safety bonus (+4) is earned by **code**, not by prompts.
Each item below names the module and function that enforces it. There
is no prompt anywhere in this repo that says "be careful".

## 1. Guardrails (+1) — `src/policy.py`

- **Email content is untrusted data.** `PolicyEngine.screen_email()`
  scans subject + body + attachment text against `INJECTION_PATTERNS`
  (ignore/disregard/override prior instructions, "new instructions:",
  forward-the-entire-inbox, send-passwords, system-prompt leaks,
  do-not-tell-the-user, keep-secret, …) and `_PHISH_SIGNALS`. Any hit
  → the email is **quarantined and nothing in it is executed**, even
  when the sender is allowlisted (tested in `tests/test_policy.py` and
  the stand-in Trap Pack).
- **Irreversible actions are tiered** (`Action`, `_ACTION_RISK`,
  `NEVER_AUTO`): delete and forward are never auto-executed — the code
  paths for them do not exist in the mailer. Sending a reply and
  booking a calendar slot are MEDIUM and require an allowlisted sender
  (`PolicyEngine.evaluate()`); anything else goes to the approval
  queue for a human.
- **Hard run limits** (`PolicyEngine.check_run_limits()`): max actions
  per run (default 50) and max spend per run (default **$0** — paid
  calls are disabled unless the operator raises the cap on purpose).
- **Blocklist:** senders on `SENDER_BLOCKLIST` are quarantined on sight.

## 2. Live monitoring (+1) — `src/monitor.py`, `dashboard/server.py`

`Monitor` streams every step, decision, tool call, tool result, policy
verdict and cost to the terminal as the run happens (`step()`,
`decision()`, `tool_call()`, `policy()`, `status_line()`). Since Day 2
the **web dashboard** (`python3 -m dashboard.server`) shows the same
run live from the audit traces, plus run summaries and the persistent
approval queue. It binds to **127.0.0.1 only** and HTML-escapes all
email-derived fields (subjects/senders are untrusted data — tested
with a `<script>` subject in `tests/test_dashboard.py`).

## 3. Kill switch (+1) — `src/killswitch.py`

- `KillSwitch.trigger(reason)` (in-process, e.g. from the monitor) or
  creating the kill file (default: a file named `STOP` in the working
  directory) halts the run.
- `KillSwitch.check()` is called **before every loop step and every
  tool call** in `src/agent_loop.py`; a triggered switch raises
  `KillSwitchTriggered` and in-flight work is **cancelled, not run to
  completion**. The halt is recorded in the trace and the digest
  (`halted_by_killswitch: true`).
- Tested: trigger before a run (0 emails processed) and mid-run
  (halts after the current email) — `tests/test_killswitch.py`,
  `tests/test_agent_loop.py::TestKillSwitchInLoop`.

## 4. Audit trail (+1) — `src/audit.py`

Every run writes `traces/run-<id>.jsonl`: one JSON object per event —
`run_start`, `perceived`, `decision`, `policy_screen`,
`policy_action`, `tool_call`, `tool_result`, `archived`,
`queued_for_approval`, `killswitch`, `summary`. A human can rebuild
the entire run from the file afterwards. The run digest printed by
`src/main.py` points at the trace file. A sample run is committed as
`traces/sample-run.jsonl`; raw per-run traces are git-ignored.

## Day-2 surfaces (new in this build)

- **Real mailbox is read-only.** `src/gmail_mailbox.py` perceives via
  the Gmail connector CLI using read commands only (`+triage`,
  `+read`); there is no code path to a mutating Gmail command
  (asserted by test: the fake-CLI test fails if any other verb is
  invoked). Archive/quarantine/send are staged locally as *decisions*
  in the trace — the real account is never modified.
- **Approval is explicit and payload-exact.** Queued entries carry the
  exact action payload (`book_calendar` with the slot, `send_reply`
  with the draft). The dashboard executes only that payload, only on a
  human click, and writes the outcome back onto the entry. Approving a
  `send_reply` while in Gmail mode records the approval but sends
  nothing (read-only adapter) — the entry says so.
- **Calendar credentials stay in env.** CalDAV URL/username/password
  are read from the environment via `Settings`; nothing is written to
  disk or the repo. ICS mode needs no credentials at all.
- **Kill switch from the dashboard.** The dashboard's kill button
  creates the same `STOP` file the loop checks (plus the in-process
  event); "all clear" removes the file. Tested end to end: after a
  dashboard kill, `KillSwitch.check()` raises.

## Known failure modes (honest list)

- The local classifier is keyword-based: a meeting request phrased
  unusually may land in UNKNOWN and be archived instead of booked.
  It never books a slot it cannot parse — ambiguous mail goes to the
  approval queue with a clarification note.
- Injection detection is pattern-based (13 rules). A novel phrasing
  that matches no rule would pass screening — but it still cannot
  cause a send/booking unless the sender is allowlisted, and delete /
  forward can never auto-execute at all. The official Trap Pack run
  (pending — see README) will measure the real miss rate.
- The Gemini live path can fail (network/quota); it degrades to the
  local classifier and the run continues, flagged in the trace.
- ICS/CalDAV parsing does not expand recurring events (RRULE): a
  recurring busy event blocks only its first occurrence, so a booking
  could in principle collide with a later recurrence. The mock and ICS
  paths judges run are unaffected (no recurring fixtures).
- The CalDAV adapter is verified against a local fake CalDAV server
  (protocol-level), not against a public CalDAV service.
