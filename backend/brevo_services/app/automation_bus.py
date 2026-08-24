"""Automation trigger dispatch (plan Step 11) — the single entry point every
trigger call site uses, replacing the ad-hoc "look up automations, background
task the send" code that used to be duplicated per-endpoint (contacts.py's
list-membership routes did this inline before this step; they now call
emit() too, for one consistent path).
"""
from typing import Optional

from sqlalchemy.orm import Session

from . import crud, models


def emit(
    db: Session,
    event_type: "models.AutomationTriggerType",
    contact_id: str,
    background_tasks=None,
    list_id: Optional[str] = None,
) -> None:
    """Finds every ACTIVE automation matching this trigger (+ trigger_config
    filter — e.g. list_id for CONTACT_ADDED_TO_LIST; automations without a
    list_id filter match every non-list trigger too, since the filter check
    is `trigger_config.get("list_id") == list_id` and both sides are None),
    creates a durable AutomationRun per match, and starts execution.

    Dispatch (plan Step 12): prefers a real Celery task
    (execute_automation_run_task.delay) so nothing runs inline in the request
    that triggered it and WAIT steps can actually be resumed later. Falls
    back to `background_tasks` (FastAPI, non-blocking but same-process) or a
    direct synchronous call only if Celery itself is unreachable (e.g. broker
    down, or a context where workers isn't configured) — the run's *state* is
    durable in the DB regardless of which dispatch path executes it.
    """
    automations = crud.AutomationCRUD.get_active_by_trigger(db, event_type, list_id)
    for automation in automations:
        run = models.AutomationRun(
            automation_id=automation.id,
            contact_id=contact_id,
            state=models.AutomationRunState.PENDING,
            trigger_event=event_type.value if hasattr(event_type, "value") else str(event_type),
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        try:
            from backend.workers.app.tasks import execute_automation_run_task
            execute_automation_run_task.delay(run.id)
            continue
        except Exception as celery_err:
            print(f"[AutomationBus] Celery dispatch failed for run {run.id}, falling back: {celery_err}")

        from .automation_engine import execute_automation_run
        if background_tasks is not None:
            background_tasks.add_task(execute_automation_run, run.id)
        else:
            execute_automation_run(run.id)
