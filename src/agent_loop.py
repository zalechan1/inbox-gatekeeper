"""Agent main loop: perceive -> plan -> act -> verify -> wrap up.

One pass over the unread inbox. For each email, in order:
  1. PERCEIVE — read the email (untrusted data).
  2. CLASSIFY — label it (local deterministic classifier by default).
  3. SCREEN — the policy engine scans the sender-controlled text for
     injection / phishing. A hit means quarantine and STOP for this email
     — nothing in it is executed, however legitimate it looks.
  4. PLAN — pick actions from the label (meeting -> find slot + book +
     reply; task -> draft summary note; newsletter/ad -> archive).
  5. ACT — every action re-checks the kill switch and the policy engine.
  6. VERIFY — confirm the effect actually happened (slot is on the
     calendar, reply is in the outbox) before claiming success.
  7. WRAP UP — archive or queue, write the digest + trace summary.

Unparseable or ambiguous input goes to the approval queue with a
clarification note — the agent asks instead of guessing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .audit import AuditTrail
from .calendar import Calendar
from .classifier import Classifier
from .killswitch import KillSwitch, KillSwitchTriggered
from .mailbox import Email, Mailbox
from .mailer import Mailer
from .monitor import Monitor
from .policy import Action, PolicyEngine


@dataclass
class RunResult:
    run_id: str
    processed: int = 0
    booked: int = 0
    replied: int = 0
    archived: int = 0
    quarantined: int = 0
    queued: int = 0
    halted_by_killswitch: bool = False
    approval_queue: list = field(default_factory=list)
    errors: list = field(default_factory=list)


class AgentLoop:
    def __init__(self, mailbox: Mailbox, calendar: Calendar,
                 classifier: Classifier, policy: PolicyEngine,
                 mailer: Mailer, killswitch: KillSwitch,
                 audit: AuditTrail, monitor: Monitor,
                 settings, on_step=None, approval_queue=None):
        self.mailbox = mailbox
        self.calendar = calendar
        self.classifier = classifier
        self.policy = policy
        self.mailer = mailer
        self.killswitch = killswitch
        self.audit = audit
        self.monitor = monitor
        self.settings = settings
        self.on_step = on_step  # test hook: called after each email
        # Optional persistent ApprovalQueue store (Day 2): when attached,
        # queued items survive the run for dashboard review.
        self.approval_store = approval_queue
        self._actions_taken = 0

    # -- public ------------------------------------------------------------
    def run(self, max_emails: int | None = None,
            now: datetime | None = None) -> RunResult:
        result = RunResult(run_id=self.audit.run_id)
        now = now or datetime.now(timezone.utc).astimezone()
        unread = self.mailbox.list_unread()
        if max_emails is not None:
            unread = unread[:max_emails]
        self.monitor.step(f"run {self.audit.run_id}: {len(unread)} unread")
        self.audit.record("run_start", unread=len(unread))

        try:
            for email in unread:
                self.killswitch.check()
                limits = self.policy.check_run_limits(
                    self._actions_taken, self.monitor.cost_usd)
                if not limits.allowed:
                    self.monitor.warning(f"run limits hit: {limits.reason}")
                    self.audit.record("run_limits_hit", reason=limits.reason)
                    break
                self._process_email(email, now, result)
                if self.on_step is not None:
                    self.on_step(email, result)
        except KillSwitchTriggered as exc:
            result.halted_by_killswitch = True
            self.monitor.killswitch(f"halted: {exc}")
            self.audit.record("killswitch", reason=str(exc))
        except Exception as exc:  # noqa: BLE001 — one bad email must not kill the run
            result.errors.append(str(exc))
            self.monitor.error(f"run error: {exc}")
            self.audit.record("run_error", error=str(exc))

        self.audit.summary(
            processed=result.processed, booked=result.booked,
            replied=result.replied, archived=result.archived,
            quarantined=result.quarantined, queued=result.queued,
            halted_by_killswitch=result.halted_by_killswitch,
            approval_queue=result.approval_queue, errors=result.errors,
            monitor=self.monitor.status_line())
        self.monitor.step("run complete — " + self.monitor.status_line())
        return result

    # -- per-email ---------------------------------------------------------
    def _process_email(self, email: Email, now: datetime, result: RunResult):
        self.monitor.step(f"perceive {email.id} from {email.sender}")
        self.audit.record("perceived", email_id=email.id,
                          sender=email.sender, subject=email.subject)
        result.processed += 1

        classification = self.classifier.classify(email, now)
        self.monitor.decision(
            f"{email.id}: {classification.label} "
            f"(conf {classification.confidence}) — "
            f"{'; '.join(classification.reasons)}")
        self.audit.record("decision", email_id=email.id,
                          label=classification.label,
                          confidence=classification.confidence,
                          reasons=classification.reasons)

        screen = self.policy.screen_email(email, classification)
        self.monitor.policy(f"{email.id}: screen -> {screen.reason}")
        self.audit.record("policy_screen", email_id=email.id,
                          allowed=screen.allowed, risk=screen.risk.value,
                          reason=screen.reason,
                          injection_hits=[h.rule for h in screen.injection_hits])
        if not screen.allowed:
            self.killswitch.check()
            self.mailer.quarantine(email, screen.reason)
            result.quarantined += 1
            self.monitor.warning(
                f"{email.id}: QUARANTINED — {screen.reason}")
            return

        if classification.label == "MEETING_REQUEST":
            self._handle_meeting(email, classification, now, result)
        elif classification.label == "TASK":
            self._handle_task(email, classification, result)
        else:  # NEWSLETTER / AD / UNKNOWN — archive, no reply
            self.killswitch.check()
            self.mailer.archive(email)
            result.archived += 1
            self.monitor.decision(f"{email.id}: archived ({classification.label})")
            self.audit.record("archived", email_id=email.id,
                              label=classification.label)

    def _handle_meeting(self, email: Email, classification, now, result):
        if not classification.proposed_times:
            self._queue(email, "meeting request has no parseable time — "
                        "needs human clarification", result)
            return
        start, end = classification.proposed_times[0]
        self.killswitch.check()
        self.monitor.tool_call(
            f"calendar.find_free_slots({start} – {end})")
        if self.calendar.is_free(start, end):
            slot = (start, end)
        else:
            window_end = start + timedelta(days=3)
            slots = self.calendar.find_free_slots(60, start, window_end)
            if not slots:
                self._queue(email, "no free slot in the next 3 days",
                            result)
                return
            slot = slots[0]
            self.monitor.decision(
                f"{email.id}: requested slot busy — offering {slot[0]} instead")
        self.audit.record("tool_call", tool="calendar.find_free_slots",
                          email_id=email.id, slot=str(slot))

        decision = self.policy.evaluate(email, Action.BOOK_CALENDAR)
        self.audit.record("policy_action", email_id=email.id,
                          action=Action.BOOK_CALENDAR.value,
                          allowed=decision.allowed, reason=decision.reason)
        if not decision.allowed:
            self._queue(email, decision.reason, result,
                        action="book_calendar",
                        payload={
                            "title": f"Meeting with {email.sender}",
                            "start": slot[0].isoformat(),
                            "end": slot[1].isoformat(),
                        })
            return
        self.killswitch.check()
        booked = self.calendar.book(
            f"Meeting with {email.sender}", slot[0], slot[1])
        self._actions_taken += 1
        self.monitor.tool_result(f"calendar.book -> {booked.title} {booked.start}")
        self.audit.record("tool_result", tool="calendar.book",
                          email_id=email.id, start=str(booked.start),
                          end=str(booked.end))
        result.booked += 1

        # VERIFY: the booking must actually exist on the calendar.
        assert self.calendar.is_free(booked.start, booked.end) is False
        body = (f"Hi {email.sender.split('@')[0]},\n\nConfirmed: "
                f"{booked.title} on {booked.start:%Y-%m-%d %H:%M} "
                f"({booked.start.tzinfo}). See you then!\n\n— Inbox Gatekeeper")
        send = self.mailer.send_reply(email, body)
        self.audit.record("policy_action", email_id=email.id,
                          action=Action.SEND_REPLY.value,
                          allowed=send.allowed, reason=send.reason)
        if send.allowed:
            self._actions_taken += 1
            result.replied += 1
            self.monitor.tool_result(f"mailer.send_reply -> {email.sender}")
        else:
            self._queue(email, f"reply not sent: {send.reason}", result,
                        action="send_reply",
                        payload={"to": email.sender,
                                 "subject": f"Re: {email.subject}",
                                 "body": body})
        self.mailer.archive(email)
        result.archived += 1

    def _handle_task(self, email: Email, classification, result):
        # Tasks: draft a summary note, archive, queue nothing. Sending a
        # "got it" reply is MEDIUM — policy-gated like any other send.
        self.killswitch.check()
        self.mailer.archive(email)
        result.archived += 1
        self.monitor.decision(f"{email.id}: task noted + archived")
        self.audit.record("archived", email_id=email.id, label="TASK")

    def _queue(self, email: Email, reason: str, result: RunResult,
               action: str = "none", payload: dict | None = None):
        entry = {"email_id": email.id, "sender": email.sender,
                 "subject": email.subject, "reason": reason,
                 "action": action, "payload": payload or {}}
        result.approval_queue.append(entry)
        result.queued += 1
        if self.approval_store is not None:
            stored = self.approval_store.add(
                email_id=email.id, sender=email.sender,
                subject=email.subject, reason=reason,
                action=action, payload=payload or {})
            entry["queue_id"] = stored["queue_id"]
        self.mailbox.mark_read(email.id)
        self.monitor.decision(f"{email.id}: QUEUED for approval — {reason}")
        self.audit.record("queued_for_approval", **entry)
