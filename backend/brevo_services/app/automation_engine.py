"""Real automation execution (plan Step 11, and the WAIT-resumption side of
Step 12). Replaces the old services.run_automation_for_contact, which ran
every step immediately in a loop with no real delay and no durable state.

Every run's progress lives in AutomationRun (state, current_step_id,
next_run_at, retry_count) — this function always reloads that row fresh from
the DB rather than trusting anything held in memory, so it's safe to resume
from a completely different process (a Celery worker after a restart, once
Step 12 wires that up) as well as to call again on an already-finished run
(idempotent no-op).
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from . import models
from .db_config import SessionLocal

MAX_STEPS_PER_INVOCATION = 50

# Runs for the same automation + contact + trigger event that started within
# this window are treated as duplicates of one trigger (older stale runs,
# e.g. from a crashed process, never block new triggers forever).
DUPLICATE_WINDOW = timedelta(hours=1)


def _schedule_resume(run_id: str, next_run_at: datetime) -> None:
    """Schedules the durable resumption of a WAITING run via Celery's ETA
    (plan Step 12) — never blocks this call, never sleeps. A Celery Beat
    sweep (tasks.sweep_waiting_automation_runs, every minute) is the backstop
    for any ETA task lost to a broker restart; this is the primary path.
    Import is lazy and failure-tolerant so automation_engine has no hard
    dependency on the workers package being importable/configured (e.g. in a
    context — like a script or test — where Celery isn't set up)."""
    from .task_dispatch import celery_worker_available
    if celery_worker_available():
        try:
            from backend.workers.app.tasks import execute_automation_run_task
            execute_automation_run_task.apply_async(args=[run_id], eta=next_run_at)
            return
        except Exception as e:
            print(f"[Automation] Could not schedule resume for run {run_id} via Celery: {e}")
    # cf261126 marketing: no worker → resume in-process for short waits (a
    # started sub-automation, a few minutes' wait). Longer waits rely on the
    # Beat sweep; the WAITING state is durable either way.
    delay = (next_run_at - datetime.now(timezone.utc)).total_seconds()
    if delay <= 3600:
        import threading
        # At least 2 s: the caller commits the WAITING state right after this returns.
        timer = threading.Timer(max(2.0, delay), execute_automation_run, args=[run_id])
        timer.daemon = True
        timer.start()
    else:
        print(f"[Automation] Run {run_id} waits {int(delay)}s; it resumes via the celery-beat sweep (no worker answered).")


def _ordered_steps(db: Session, automation_id: str):
    return (
        db.query(models.AutomationMessage)
        .filter(models.AutomationMessage.automation_id == automation_id)
        .order_by(models.AutomationMessage.step_order)
        .all()
    )


def _next_linear_step(step, ordered_steps):
    """Falls back to "the next one in step_order" when a step doesn't set
    next_step_id explicitly — keeps every automation created before branching
    existed working exactly as it did (a flat ordered list)."""
    try:
        idx = next(i for i, s in enumerate(ordered_steps) if s.id == step.id)
    except StopIteration:
        return None
    return ordered_steps[idx + 1] if idx + 1 < len(ordered_steps) else None


def _log(db: Session, run: models.AutomationRun, status, detail: str, message_id=None):
    db.add(models.AutomationLog(
        automation_id=run.automation_id, contact_id=run.contact_id, run_id=run.id,
        message_id=message_id, status=status, detail=detail,
    ))


def _execute_step(db: Session, run: models.AutomationRun, step: models.AutomationMessage, contact: models.Contact):
    """Performs one step's action. Returns the step to advance to next, or
    the sentinel "WAIT" (a str) if this step paused the run, or None if the
    run should complete. Raises on failure — the caller retries/fails the run."""
    step_type = step.step_type
    config = step.config or {}

    if step_type == models.AutomationStepType.SEND_EMAIL:
        from .email_service import EmailService
        from .services import render_marketing_email
        # Same rendering as campaigns: tolerant {{ token }} replacement, all
        # contact fields, and {{unsubscribe}} → the real unsubscribe link.
        subject, content = render_marketing_email(step.subject or "", step.content or "", contact)
        ok = EmailService.send_automation_email(contact.email, subject, content)
        _log(db, run, models.AutomationLogStatus.SENT if ok else models.AutomationLogStatus.FAILED,
             f"Email '{subject}' {'sent' if ok else 'failed to send'}", message_id=step.id)

    elif step_type == models.AutomationStepType.WAIT:
        minutes = config.get("minutes", step.delay_minutes or 0)
        next_step = step.next_step_id and db.query(models.AutomationMessage).filter(models.AutomationMessage.id == step.next_step_id).first()
        if not next_step:
            next_step = _next_linear_step(step, _ordered_steps(db, run.automation_id))
        run.state = models.AutomationRunState.WAITING
        run.next_run_at = datetime.now(timezone.utc) + timedelta(minutes=max(0, minutes))
        run.current_step_id = next_step.id if next_step else None
        _log(db, run, models.AutomationLogStatus.SENT,
             f"Waiting {minutes} minute(s) until {run.next_run_at.isoformat()}", message_id=step.id)
        _schedule_resume(run.id, run.next_run_at)
        return "WAIT"

    elif step_type == models.AutomationStepType.WAIT_UNTIL_EVENT:
        minutes = config.get("timeout_minutes", 60)
        next_step = step.next_step_id and db.query(models.AutomationMessage).filter(models.AutomationMessage.id == step.next_step_id).first()
        if not next_step:
            next_step = _next_linear_step(step, _ordered_steps(db, run.automation_id))
        run.state = models.AutomationRunState.WAITING
        run.next_run_at = datetime.now(timezone.utc) + timedelta(minutes=max(0, minutes))
        run.current_step_id = next_step.id if next_step else None
        _log(db, run, models.AutomationLogStatus.SENT,
             f"Wait until event '{config.get('event_name', 'any')}' or timeout ({minutes} min)", message_id=step.id)
        _schedule_resume(run.id, run.next_run_at)
        return "WAIT"

    elif step_type == models.AutomationStepType.CONDITION:
        from .segments_engine import evaluate_condition
        cond = config.get("condition") or config
        result = evaluate_condition(db, contact.id, cond)
        _log(db, run, models.AutomationLogStatus.SENT, f"Condition evaluated to {result}", message_id=step.id)
        next_id = step.branch_true_step_id if result else step.branch_false_step_id
        if next_id:
            return db.query(models.AutomationMessage).filter(models.AutomationMessage.id == next_id).first()
        return _next_linear_step(step, _ordered_steps(db, run.automation_id))

    elif step_type == models.AutomationStepType.PERCENTAGE_SPLIT:
        import random
        split_pct = float(config.get("percentage", 50))
        roll = random.uniform(0, 100)
        result = roll <= split_pct
        _log(db, run, models.AutomationLogStatus.SENT, f"Percentage split ({split_pct}%) rolled {roll:.1f} -> {'True Branch' if result else 'False Branch'}", message_id=step.id)
        next_id = step.branch_true_step_id if result else step.branch_false_step_id
        if next_id:
            return db.query(models.AutomationMessage).filter(models.AutomationMessage.id == next_id).first()
        return _next_linear_step(step, _ordered_steps(db, run.automation_id))

    elif step_type == models.AutomationStepType.ADD_TO_LIST:
        from . import crud
        list_id = config.get("list_id")
        if list_id:
            crud.ContactCRUD.add_to_list(db, contact.id, list_id, actor_id=None)
        _log(db, run, models.AutomationLogStatus.SENT, f"Added to list {list_id}", message_id=step.id)

    elif step_type == models.AutomationStepType.REMOVE_FROM_LIST:
        from . import crud
        list_id = config.get("list_id")
        if list_id:
            crud.ContactCRUD.remove_from_list(db, contact.id, list_id, actor_id=None)
        _log(db, run, models.AutomationLogStatus.SENT, f"Removed from list {list_id}", message_id=step.id)

    elif step_type == models.AutomationStepType.UPDATE_CONTACT:
        from sqlalchemy.orm.attributes import flag_modified
        fields = config.get("fields") or {}
        for field, value in fields.items():
            if hasattr(contact, field):
                setattr(contact, field, value)
            else:
                attrs = dict(contact.attributes or {})
                attrs[field] = value
                contact.attributes = attrs
                flag_modified(contact, "attributes")
        _log(db, run, models.AutomationLogStatus.SENT, f"Updated contact fields: {list(fields.keys())}", message_id=step.id)

    elif step_type == models.AutomationStepType.ADD_TAG:
        from sqlalchemy.orm.attributes import flag_modified
        tag = config.get("tag")
        if tag:
            tags = list(contact.tags or [])
            if tag not in tags:
                tags.append(tag)
                contact.tags = tags
                flag_modified(contact, "tags")
        _log(db, run, models.AutomationLogStatus.SENT, f"Added tag '{tag}'", message_id=step.id)

    elif step_type == models.AutomationStepType.REMOVE_TAG:
        from sqlalchemy.orm.attributes import flag_modified
        tag = config.get("tag")
        if tag and contact.tags:
            tags = [t for t in (contact.tags or []) if t != tag]
            contact.tags = tags
            flag_modified(contact, "tags")
        _log(db, run, models.AutomationLogStatus.SENT, f"Removed tag '{tag}'", message_id=step.id)

    elif step_type == models.AutomationStepType.CHANGE_STATUS:
        status_value = config.get("status")
        if status_value in (s.value for s in models.ContactStatus):
            contact.status = status_value
        _log(db, run, models.AutomationLogStatus.SENT, f"Changed status to '{status_value}'", message_id=step.id)

    elif step_type == models.AutomationStepType.START_AUTOMATION:
        target_id = config.get("automation_id") or config.get("target_automation_id")
        if target_id:
            target_run = models.AutomationRun(
                automation_id=target_id, contact_id=contact.id,
                state=models.AutomationRunState.PENDING, trigger_event=f"automation:{run.automation_id}",
            )
            db.add(target_run)
            db.commit()
            db.refresh(target_run)
            _schedule_resume(target_run.id, datetime.now(timezone.utc))
        _log(db, run, models.AutomationLogStatus.SENT, f"Started automation {target_id}", message_id=step.id)

    elif step_type == models.AutomationStepType.END_AUTOMATION:
        _log(db, run, models.AutomationLogStatus.SENT, "Automation ended", message_id=step.id)
        return None

    elif step_type in (
        models.AutomationStepType.CREATE_CRM_TASK,
        models.AutomationStepType.CREATE_DEAL,
        models.AutomationStepType.UPDATE_DEAL,
    ):
        _execute_crm_action(db, run, step, contact, config)

    else:
        _log(db, run, models.AutomationLogStatus.SKIPPED, f"Unknown step type '{step_type}'", message_id=step.id)

    if step.next_step_id:
        return db.query(models.AutomationMessage).filter(models.AutomationMessage.id == step.next_step_id).first()

    if _is_in_branch(db, step):
        return None

    return _next_linear_step(step, _ordered_steps(db, run.automation_id))


def _is_in_branch(db: Session, step: models.AutomationMessage) -> bool:
    from sqlalchemy import or_
    curr_id = step.id
    visited = set()
    while curr_id and curr_id not in visited:
        visited.add(curr_id)
        parent_branch = db.query(models.AutomationMessage).filter(
            models.AutomationMessage.automation_id == step.automation_id,
            or_(models.AutomationMessage.branch_true_step_id == curr_id, models.AutomationMessage.branch_false_step_id == curr_id)
        ).first()
        if parent_branch:
            return True
        parent_next = db.query(models.AutomationMessage).filter(
            models.AutomationMessage.automation_id == step.automation_id,
            models.AutomationMessage.next_step_id == curr_id
        ).first()
        if parent_next:
            curr_id = parent_next.id
        else:
            break
    return False


def _execute_crm_action(db: Session, run, step, contact: models.Contact, config: dict):
    """CRM actions write into we_travel_service's own tables (crm_tasks,
    opportunities) via parameterized raw SQL — the same cross-schema pattern
    already used everywhere else in this codebase (no service imports
    another service's ORM models directly). Requires a linked
    we_travel_contact_id; if the contact was never linked to a CRM contact
    (e.g. a marketing-only contact from a form import), the action is
    skipped and logged rather than failing the whole run."""
    from sqlalchemy import text
    import uuid

    if not contact.we_travel_contact_id:
        _log(db, run, models.AutomationLogStatus.SKIPPED,
             f"{step.step_type.value}: contact has no linked CRM record", message_id=step.id)
        return

    if step.step_type == models.AutomationStepType.CREATE_CRM_TASK:
        db.execute(text(
            "INSERT INTO we_travel.crm_tasks (id, contact_id, title, due_date, completed, assigned_to) "
            "VALUES (:id, :contact_id, :title, :due_date, false, :assigned_to)"
        ), {
            "id": str(uuid.uuid4()), "contact_id": contact.we_travel_contact_id,
            "title": config.get("title") or "Automation follow-up",
            "due_date": config.get("due_date"), "assigned_to": config.get("assigned_to"),
        })
        _log(db, run, models.AutomationLogStatus.SENT, f"Created CRM task '{config.get('title')}'", message_id=step.id)

    elif step.step_type == models.AutomationStepType.CREATE_DEAL:
        stage_id = config.get("stage_id")
        if not stage_id:
            row = db.execute(text(
                "SELECT id FROM we_travel.pipeline_stages ORDER BY order_index ASC LIMIT 1"
            )).fetchone()
            stage_id = row[0] if row else None
        if not stage_id:
            _log(db, run, models.AutomationLogStatus.SKIPPED, "Create deal: no pipeline stage available", message_id=step.id)
            return
        db.execute(text(
            "INSERT INTO we_travel.opportunities (id, title, contact_id, stage_id, source, value) "
            "VALUES (:id, :title, :contact_id, :stage_id, :source, :value)"
        ), {
            "id": str(uuid.uuid4()), "title": config.get("title") or "Automation-created deal",
            "contact_id": contact.we_travel_contact_id, "stage_id": stage_id,
            "source": "Automation", "value": config.get("value"),
        })
        _log(db, run, models.AutomationLogStatus.SENT, f"Created deal '{config.get('title')}'", message_id=step.id)

    elif step.step_type == models.AutomationStepType.UPDATE_DEAL:
        opp_id = config.get("opportunity_id")
        stage_id = config.get("stage_id")
        if opp_id and stage_id:
            db.execute(text(
                "UPDATE we_travel.opportunities SET stage_id = :stage_id, last_activity_at = NOW() WHERE id = :id"
            ), {"stage_id": stage_id, "id": opp_id})
            _log(db, run, models.AutomationLogStatus.SENT, f"Updated deal {opp_id} to stage {stage_id}", message_id=step.id)
        else:
            _log(db, run, models.AutomationLogStatus.SKIPPED, "Update deal: missing opportunity_id/stage_id", message_id=step.id)


def execute_automation_run(run_id: str) -> None:
    db = SessionLocal()
    try:
        run = db.query(models.AutomationRun).filter(models.AutomationRun.id == run_id).first()
        if not run or run.state in (
            models.AutomationRunState.COMPLETED, models.AutomationRunState.FAILED, models.AutomationRunState.CANCELLED,
        ):
            return  # idempotency guard — a duplicate/late trigger for an already-finished run is a no-op

        # Atomic claim: only one executor (Celery worker OR web process) may
        # run a given run. Anyone else finds it already RUNNING and stops,
        # so a step's email can't be sent twice.
        claimed = (
            db.query(models.AutomationRun)
            .filter(
                models.AutomationRun.id == run_id,
                models.AutomationRun.state.in_((models.AutomationRunState.PENDING, models.AutomationRunState.WAITING)),
            )
            .update({models.AutomationRun.state: models.AutomationRunState.RUNNING}, synchronize_session=False)
        )
        db.commit()
        if not claimed:
            return  # already being executed elsewhere (in progress)
        db.refresh(run)

        # Duplicate trigger guard: another run of the same automation for the
        # same contact and trigger event is already in progress → skip this one.
        # The older run wins (ties broken by id) so two simultaneous
        # duplicates can never cancel each other.
        if run.trigger_event and not run.current_step_id and run.started_at is not None:
            from sqlalchemy import and_, or_
            duplicate = db.query(models.AutomationRun.id).filter(
                models.AutomationRun.id != run.id,
                models.AutomationRun.automation_id == run.automation_id,
                models.AutomationRun.contact_id == run.contact_id,
                models.AutomationRun.trigger_event == run.trigger_event,
                models.AutomationRun.state == models.AutomationRunState.RUNNING,
                models.AutomationRun.started_at >= run.started_at - DUPLICATE_WINDOW,
                or_(
                    models.AutomationRun.started_at < run.started_at,
                    and_(models.AutomationRun.started_at == run.started_at, models.AutomationRun.id < run.id),
                ),
            ).first()
            if duplicate is not None:
                run.state = models.AutomationRunState.CANCELLED
                run.error = f"Skipped: run {duplicate[0]} for the same trigger event is already in progress"
                _log(db, run, models.AutomationLogStatus.SKIPPED, run.error)
                db.commit()
                return

        automation = db.query(models.Automation).filter(models.Automation.id == run.automation_id).first()
        contact = db.query(models.Contact).filter(models.Contact.id == run.contact_id).first()
        if not automation or not contact:
            run.state = models.AutomationRunState.FAILED
            run.failed_at = datetime.now(timezone.utc)
            run.error = "Automation or contact no longer exists"
            db.commit()
            return

        if automation.status != models.AutomationStatus.ACTIVE:
            _log(db, run, models.AutomationLogStatus.SKIPPED, "Automation is not active")
            run.state = models.AutomationRunState.CANCELLED
            db.commit()
            return

        ordered = _ordered_steps(db, automation.id)
        if not ordered:
            run.state = models.AutomationRunState.COMPLETED
            run.completed_at = datetime.now(timezone.utc)
            db.commit()
            return

        run.state = models.AutomationRunState.RUNNING
        current = (
            db.query(models.AutomationMessage).filter(models.AutomationMessage.id == run.current_step_id).first()
            if run.current_step_id else ordered[0]
        )

        for _ in range(MAX_STEPS_PER_INVOCATION):
            if current is None:
                run.state = models.AutomationRunState.COMPLETED
                run.completed_at = datetime.now(timezone.utc)
                break

            if contact.status != models.ContactStatus.SUBSCRIBED and current.step_type == models.AutomationStepType.SEND_EMAIL:
                _log(db, run, models.AutomationLogStatus.SKIPPED, "Contact is unsubscribed — email step skipped", message_id=current.id)
                current = _next_linear_step(current, ordered) if current.next_step_id is None else (
                    db.query(models.AutomationMessage).filter(models.AutomationMessage.id == current.next_step_id).first()
                )
                run.current_step_id = current.id if current else None
                db.commit()
                continue

            result = _execute_step(db, run, current, contact)

            if result == "WAIT":
                # run.state/next_run_at/current_step_id (pointing at the step
                # to resume AT, not the wait step itself) were already set
                # inside _execute_step — must not be overwritten here.
                db.commit()
                break

            current = result
            run.current_step_id = current.id if current else None
            db.commit()
        else:
            run.state = models.AutomationRunState.FAILED
            run.failed_at = datetime.now(timezone.utc)
            run.error = f"Exceeded {MAX_STEPS_PER_INVOCATION} steps in one run — possible misconfigured loop"

        db.commit()
    except Exception as e:
        db.rollback()
        try:
            run = db.query(models.AutomationRun).filter(models.AutomationRun.id == run_id).first()
            if run:
                run.retry_count = (run.retry_count or 0) + 1
                run.state = models.AutomationRunState.FAILED
                run.failed_at = datetime.now(timezone.utc)
                run.error = str(e)
                db.commit()
        except Exception:
            pass
        print(f"[Automation] Error executing run {run_id}: {e}")
    finally:
        db.close()
