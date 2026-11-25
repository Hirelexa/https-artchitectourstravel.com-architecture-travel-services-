"""Decides where background marketing work runs (client feedback 26/11, B9).

Before: campaign sends and automation runs were handed to Celery with
``.delay()``. If Redis was up but no worker was running, ``.delay()``
"succeeded", nothing ever picked the task up and the campaign hung in
"sending" forever. Automations went the other way: emit() ran every run in
Celery AND in the web process, so emails could go out twice.

Now every dispatch asks ``celery_worker_available()`` first (a Celery ping
with a short timeout, cached for a few seconds) and runs the job exactly once:
in Celery when a worker answers, otherwise in-process as a FastAPI background
task (or a plain thread when no BackgroundTasks object is available).
"""
import os
import threading
import time
from typing import Callable, Optional

_PING_TIMEOUT_SECONDS = float(os.getenv("CELERY_PING_TIMEOUT_SECONDS", "1.0"))
_CACHE_TTL_SECONDS = float(os.getenv("CELERY_PING_CACHE_SECONDS", "30"))

_cache_lock = threading.Lock()
_cache: dict = {"value": None, "at": 0.0}


def _redis_reachable(url: str) -> bool:
    try:
        import redis  # redis-py is already a dependency (Celery broker)
        client = redis.Redis.from_url(url, socket_connect_timeout=_PING_TIMEOUT_SECONDS, socket_timeout=_PING_TIMEOUT_SECONDS)
        return bool(client.ping())
    except Exception:
        return False


def _ping_workers() -> bool:
    if os.getenv("MARKETING_FORCE_IN_PROCESS", "").lower() in ("1", "true", "yes"):
        return False
    try:
        from backend.workers.app.celery_app import celery, REDIS_URL
    except Exception as e:
        print(f"[Dispatch] Celery app not importable, running in-process: {e}")
        return False
    # Check the broker first with a hard socket timeout: celery's own
    # connection retry logic can block for a long time when Redis is down.
    if not _redis_reachable(REDIS_URL):
        return False
    try:
        replies = celery.control.ping(timeout=_PING_TIMEOUT_SECONDS)
        return bool(replies)
    except Exception as e:
        print(f"[Dispatch] Celery worker ping failed: {e}")
        return False


def celery_worker_available(force_refresh: bool = False) -> bool:
    """True when at least one Celery worker answered a ping recently."""
    now = time.monotonic()
    with _cache_lock:
        if not force_refresh and _cache["value"] is not None and now - _cache["at"] < _CACHE_TTL_SECONDS:
            return _cache["value"]
    value = _ping_workers()
    with _cache_lock:
        _cache["value"] = value
        _cache["at"] = time.monotonic()
    return value


def _run_in_process(fn: Callable, arg: str, background_tasks=None) -> str:
    if background_tasks is not None:
        background_tasks.add_task(fn, arg)
    else:
        threading.Thread(target=fn, args=(arg,), daemon=True).start()
    return "in_process"


def dispatch_campaign_send(campaign_id: str, background_tasks=None) -> str:
    """Runs services.send_campaign_emails exactly once. Returns "celery" or
    "in_process"."""
    from .services import send_campaign_emails
    if celery_worker_available():
        try:
            from backend.workers.app.tasks import send_campaign_task
            send_campaign_task.delay(campaign_id)
            return "celery"
        except Exception as e:
            print(f"[Dispatch] Celery dispatch of campaign {campaign_id} failed, running in-process: {e}")
    return _run_in_process(send_campaign_emails, campaign_id, background_tasks)


def dispatch_automation_run(run_id: str, background_tasks=None, inline: bool = False) -> str:
    """Runs automation_engine.execute_automation_run exactly once. ``inline``
    runs it synchronously when no worker is available (used by callers that
    have no BackgroundTasks and are already off the request path)."""
    from .automation_engine import execute_automation_run
    if celery_worker_available():
        try:
            from backend.workers.app.tasks import execute_automation_run_task
            execute_automation_run_task.delay(run_id)
            return "celery"
        except Exception as e:
            print(f"[Dispatch] Celery dispatch of automation run {run_id} failed, running in-process: {e}")
    if inline and background_tasks is None:
        execute_automation_run(run_id)
        return "in_process"
    return _run_in_process(execute_automation_run, run_id, background_tasks)


_SCHEDULER_HEARTBEAT_KEY = "marketing:scheduler:last_seen"


def _redis_url() -> str:
    return os.getenv("REDIS_URL", "redis://redis:6379/0")


def record_scheduler_heartbeat() -> None:
    """Called by the celery-beat driven sweep so the admin UI can tell
    whether scheduled campaigns will actually go out."""
    try:
        import redis
        from datetime import datetime, timezone
        client = redis.Redis.from_url(_redis_url(), socket_connect_timeout=_PING_TIMEOUT_SECONDS, socket_timeout=_PING_TIMEOUT_SECONDS)
        client.set(_SCHEDULER_HEARTBEAT_KEY, datetime.now(timezone.utc).isoformat(), ex=7 * 24 * 3600)
    except Exception:
        pass


def scheduler_last_seen() -> Optional[str]:
    """ISO timestamp of the last scheduled-campaign sweep, or None."""
    try:
        import redis
        client = redis.Redis.from_url(_redis_url(), socket_connect_timeout=_PING_TIMEOUT_SECONDS, socket_timeout=_PING_TIMEOUT_SECONDS)
        value = client.get(_SCHEDULER_HEARTBEAT_KEY)
        return value.decode("utf-8") if isinstance(value, bytes) else value
    except Exception:
        return None


def worker_status() -> dict:
    available = celery_worker_available()
    return {
        "worker_available": available,
        "mode": "celery" if available else "in_process",
    }
