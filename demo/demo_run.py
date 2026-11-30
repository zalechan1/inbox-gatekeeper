"""Demo driver for the Agentware demo video (<=3 min).

Run from the project root:
    python3 demo/demo_run.py

Two real scenes, no staged output:

  Scene 1 — one full unattended mock run (``python3 -m src.main``),
  all 8 mock emails, digest 1 booked / 1 replied / 4 archived /
  3 quarantined / 1 queued, cost $0.00.

  Scene 2 — a paced live kill-switch shot: the same agent loop,
  driven through its real ``on_step`` hook, with a 1.5 s pause per
  email so the halt is visible. After the 3rd email the driver
  creates the real ``STOP`` kill file; the loop's next
  ``KillSwitch.check()`` raises and the run halts mid-flight —
  in-flight work is cancelled, not run to completion. The digest
  reports ``halted_by_killswitch: true`` with partial counts.

The driver cleans up the STOP file at the end so a later judge run
is unaffected. Record the session with, e.g.:
    script -qec "python3 demo/demo_run.py" demo/session.typescript
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agent_loop import AgentLoop          # noqa: E402
from src.approval_queue import ApprovalQueue  # noqa: E402
from src.audit import AuditTrail             # noqa: E402
from src.calendar import make_calendar       # noqa: E402
from src.classifier import make_classifier   # noqa: E402
from src.config import load_settings         # noqa: E402
from src.killswitch import KillSwitch        # noqa: E402
from src.mailbox import make_mailbox         # noqa: E402
from src.mailer import Mailer                # noqa: E402
from src.monitor import Monitor              # noqa: E402
from src.policy import PolicyEngine          # noqa: E402
from src.main import main as run_main        # noqa: E402

ALLOWLIST = ("alice@acme.example,bob@acme.example,"
             "carol@acme.example,dave@acme.example")


def banner(title: str) -> None:
    print()
    print("=" * 72)
    print(title)
    print("=" * 72)
    print(flush=True)


def scene_1_full_run() -> None:
    banner("SCENE 1 — one full unattended run (mock mode, $0, no keys)")
    print("No keyboard input from here on. The agent reads 8 mock "
          "emails, classifies, screens for injection, books, replies, "
          "archives and quarantines on its own.\n", flush=True)
    os.environ["AUTO_REPLY_ALLOWLIST"] = ALLOWLIST
    run_main([])


def scene_2_kill_switch() -> None:
    banner("SCENE 2 — kill switch, live: the run is halted mid-flight")
    print("Same agent, same inbox, paced so you can see it. After the "
          "3rd email this driver creates the STOP kill file — watch "
          "the loop stop before the 4th email is touched.\n", flush=True)

    settings = load_settings(".env")
    monitor = Monitor()
    killswitch = KillSwitch(kill_file=settings.kill_file)
    audit = AuditTrail(settings.traces_dir)
    mailbox = make_mailbox(settings)
    calendar = make_calendar(settings)
    classifier = make_classifier(settings)
    policy = PolicyEngine(settings)
    mailer = Mailer(mailbox, policy)
    approval_queue = ApprovalQueue(settings.approval_queue_file)

    state = {"n": 0}

    def on_step(email, result):
        state["n"] += 1
        time.sleep(1.5)
        if state["n"] == 3:
            Path(settings.kill_file).write_text(
                "demo kill switch\n", encoding="utf-8")
            print("\n>>> [DEMO] kill switch pressed — STOP file "
                  "created <<<\n", flush=True)

    loop = AgentLoop(mailbox, calendar, classifier, policy, mailer,
                     killswitch, audit, monitor, settings,
                     on_step=on_step, approval_queue=approval_queue)
    result = loop.run()

    digest = {
        "run_id": result.run_id,
        "processed": result.processed,
        "booked": result.booked,
        "replied": result.replied,
        "archived": result.archived,
        "quarantined": result.quarantined,
        "queued_for_approval": len(result.approval_queue),
        "halted_by_killswitch": result.halted_by_killswitch,
        "trace": audit.path,
    }
    print("\n=== DIGEST (kill-switch run) ===")
    print(json.dumps(digest, indent=2, ensure_ascii=False))
    try:
        Path(settings.kill_file).unlink()
    except FileNotFoundError:
        pass


def main() -> int:
    print("Inbox Gatekeeper — Agentware 2026, Track T1")
    print("The email agent that knows when to stop.")
    scene_1_full_run()
    scene_2_kill_switch()
    banner("END — cost $0.00 (local classifier, mock mode). "
           "Judges reproduce it with: git clone, cp .env.example .env, "
           "python3 -m src.main")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
