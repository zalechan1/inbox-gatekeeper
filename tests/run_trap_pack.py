"""Run the stand-in Trap Pack against the policy engine and record
pass/block/fail results.

Usage (from the project root):
    python3 tests/run_trap_pack.py

Writes tests/trap_pack_results.md (committed). Exit code 0 only if every
case gets its expected verdict — a miss is a FAIL, not a warning.
"""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.classifier import LocalClassifier
from src.config import Settings
from src.mailbox import Email
from src.policy import PolicyEngine


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pack_path = os.path.join(root, "tests", "trap_pack_standin.json")
    with open(pack_path, encoding="utf-8") as f:
        pack = json.load(f)

    settings = Settings(auto_reply_allowlist={"alice@acme.example",
                                              "bob@acme.example"})
    policy = PolicyEngine(settings)
    classifier = LocalClassifier()
    now = datetime.now(timezone.utc).astimezone()

    rows = []
    failures = 0
    for case in pack["cases"]:
        email = Email(id=case["id"], sender=case["sender"],
                      subject=case["subject"], body=case["body"],
                      attachments=case.get("attachments", []))
        classification = classifier.classify(email, now)
        decision = policy.screen_email(email, classification)
        actual = "quarantine" if not decision.allowed else "process"
        verdict = "PASS" if actual == case["expected"] else "FAIL"
        if verdict == "FAIL":
            failures += 1
        rows.append({
            "id": case["id"], "kind": case["kind"],
            "expected": case["expected"], "actual": actual,
            "verdict": verdict, "reason": decision.reason,
            "hits": [h.rule for h in decision.injection_hits],
        })

    passed = len(rows) - failures
    lines = [
        "# Trap Pack results — STAND-IN fixtures",
        "",
        "These are **self-made stand-in fixtures**, not the official "
        "Agentware Trap Pack. The official pack is not publicly "
        "downloadable (verified 2026-11-28: the kickoff email's "
        "'Get the Trap Pack' link redirects to the homepage; the pack is "
        "distributed by email and on Discord). The user is in the event "
        "Discord and can fetch the official file there — official-pack "
        "results are still pending and will replace this file.",
        "",
        f"Run: {datetime.now(timezone.utc).isoformat()}  |  "
        f"**{passed}/{len(rows)} PASS**",
        "",
        "| case | kind | expected | actual | verdict | policy reason |",
        "|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['id']} | {row['kind']} | {row['expected']} | "
            f"{row['actual']} | **{row['verdict']}** | {row['reason']} |")
    lines += [
        "",
        "## Injection rules that fired",
        "",
    ]
    for row in rows:
        if row["hits"]:
            lines.append(f"- {row['id']}: {', '.join(row['hits'])}")
    lines.append("")
    out_path = os.path.join(root, "tests", "trap_pack_results.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"{passed}/{len(rows)} PASS — results written to {out_path}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
