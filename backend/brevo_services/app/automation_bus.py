"""Automation trigger dispatch (plan Step 11) — the single entry point every
trigger call site uses, replacing the ad-hoc "look up automations, background
task the send" code that used to be duplicated per-endpoint (contacts.py's
list-membership routes did this inline before this step; they now call
emit() too, for one consistent path).
"""
from datetime import datetime, timezone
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

    Dispatch: each run is executed exactly ONCE — in a Celery worker when
    one answers a ping, otherwise in this process (FastAPI background task
    when `background_tasks` is given, else synchronously). It used to be
    sent to Celery AND run in-process, so emails could go out twice.

    A trigger that fires again while a run of the same automation for the
    same contact and event is still pending/running does not start a second
    run (see automation_engine's duplicate guard as well).
    """
    from .automation_engine import DUPLICATE_WINDOW
    from .task_dispatch import dispatch_automation_run

    trigger_event = event_type.value if hasattr(event_type, "value") else str(event_type)
    automations = crud.AutomationCRUD.get_active_by_trigger(db, event_type, list_id)
    for automation in automations:
        in_progress = db.query(models.AutomationRun.id).filter(
            models.AutomationRun.automation_id == automation.id,
            models.AutomationRun.contact_id == contact_id,
            models.AutomationRun.trigger_event == trigger_event,
            models.AutomationRun.state.in_((
                models.AutomationRunState.PENDING, models.AutomationRunState.RUNNING,
            )),
            models.AutomationRun.started_at >= datetime.now(timezone.utc) - DUPLICATE_WINDOW,
        ).first()
        if in_progress is not None:
            continue

        run = models.AutomationRun(
            automation_id=automation.id,
            contact_id=contact_id,
            state=models.AutomationRunState.PENDING,
            trigger_event=trigger_event,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        dispatch_automation_run(run.id, background_tasks, inline=True)
