"""Inbox Gatekeeper — entry point.

Usage (from the project root):
    python3 -m src.main                 # mock mode, zero cost
    python3 -m src.main --max-emails 3  # process at most 3 emails
    python3 -m src.main --quiet         # suppress live monitor output

Create a file named STOP in the working directory (or press the monitor
kill switch) to halt the run mid-flight. The run still writes its trace.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Inbox Gatekeeper")
    parser.add_argument("--max-emails", type=int, default=None)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--env", default=".env")
    args = parser.parse_args(argv)

    settings = load_settings(args.env)
    monitor = Monitor(quiet=args.quiet)
    killswitch = KillSwitch(kill_file=settings.kill_file)
    audit = AuditTrail(settings.traces_dir)
    mailbox = make_mailbox(settings)
    calendar = make_calendar(settings)
    classifier = make_classifier(settings)
    policy = PolicyEngine(settings)
    mailer = Mailer(mailbox, policy)

    monitor.step(
        f"mode: mailbox={settings.mailbox_mode} calendar={settings.calendar_mode} "
        f"classifier={'gemini-live' if settings.live_model_enabled else 'local'} "
        f"allowlist={sorted(settings.auto_reply_allowlist) or '(empty)'}")
    approval_queue = ApprovalQueue(settings.approval_queue_file)
    loop = AgentLoop(mailbox, calendar, classifier, policy, mailer,
                     killswitch, audit, monitor, settings,
                     approval_queue=approval_queue)
    result = loop.run(max_emails=args.max_emails)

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
        "approval_queue_file": settings.approval_queue_file,
    }
    print("\n=== DIGEST ===")
    print(json.dumps(digest, indent=2, ensure_ascii=False))
    if result.approval_queue:
        print("\n=== APPROVAL QUEUE ===")
        for item in result.approval_queue:
            print(f"  - {item['email_id']}: {item['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
