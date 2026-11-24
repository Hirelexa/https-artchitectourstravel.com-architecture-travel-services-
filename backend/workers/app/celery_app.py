import os
from dotenv import load_dotenv
load_dotenv()
from celery import Celery

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")

celery = Celery(
    "tasks",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["backend.workers.app.tasks"]
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    # Native marketing platform periodic tasks (plan Step 12) — run only
    # inside a `celery -A backend.workers.app.celery_app beat` process (see
    # docker-compose.yml's celery-beat service); the worker itself just
    # executes whatever these enqueue.
    beat_schedule={
        "sweep-waiting-automation-runs": {
            "task": "tasks.sweep_waiting_automation_runs",
            "schedule": 60.0,
        },
        "dispatch-scheduled-campaigns": {
            "task": "tasks.dispatch_scheduled_campaigns",
            "schedule": 60.0,
        },
        # Make Your Own Trip: nudge customers as staged payments come due.
        "mot-payment-schedule-reminders": {
            "task": "tasks.mot_payment_schedule_reminders",
            "schedule": 6 * 60 * 60.0,   # every 6 hours
        },
        # All trips: 7-day pre-departure and 7-day payment reminders sweep
        "scheduled-departure-and-payment-reminders": {
            "task": "tasks.scheduled_departure_and_payment_reminders",
            "schedule": 60 * 60.0,  # every hour
        },
        # Trips site: Open trips -> PAST when their dates pass, participant
        # task stage emails (idempotent; main.py runs the same jobs in-process).
        "trips-scheduled-jobs": {
            "task": "tasks.trips_scheduled_jobs",
            "schedule": 3 * 60 * 60.0,  # every 3 hours
        },
    },
)
