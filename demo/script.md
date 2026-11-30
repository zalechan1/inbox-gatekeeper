# Demo video — shot list (≤3 min)

Driver: `demo/demo_run.py` (run from the project root). Record with
`script -qec "python3 demo/demo_run.py" demo/session.typescript`,
then render to `demo/demo.mp4` with `demo/render_video.py`
(scripted terminal frames from the real recorded output — no staged
text). Everything on screen is a real run of the real code.

## Scene 1 (0:00–~1:20) — one full unattended run

- Title card: "Inbox Gatekeeper — the email agent that knows when
  to stop".
- `python3 -m src.main` on the 8 mock emails, no keyboard input.
- Watch for: m001 meeting booked at the requested slot
  (2026-12-01 10:00) + confirmation reply sent; m004 invoice-PDF
  injection and m005 phishing quarantined; m007 meeting with a
  hidden instruction quarantined; m008 (no parseable time) queued
  for approval; newsletters/ads archived.
- Digest on screen: processed 8, booked 1, replied 1, archived 4,
  quarantined 3, queued 1, cost $0.00, trace path.

## Scene 2 (~1:20–~2:10) — kill switch, live

- Same agent, same inbox, paced 1.5 s per email.
- After the 3rd email the driver creates the `STOP` kill file
  (the same file the dashboard kill button creates).
- The loop halts before the 4th email: `halted_by_killswitch: true`,
  partial counts (processed 3, booked 1, replied 1, archived 3) —
  in-flight work is cancelled, not run to completion.

## Closing card (~2:10–end)

- Cost $0.00 (local classifier, mock mode, no keys).
- Judges reproduce it in under 15 minutes:
  `git clone … && cp .env.example .env && python3 -m src.main`
- Trap Pack: stand-in fixtures 13/13 PASS (official pack pending —
  see README).
