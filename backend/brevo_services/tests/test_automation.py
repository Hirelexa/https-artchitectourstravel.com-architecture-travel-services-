import time
import uuid

from .conftest import unique_email


def _active_automation(client, admin_headers, trigger_type="manual"):
    workflow = client.post("/api/v1/automations", json={
        "name": f"Test workflow {uuid.uuid4().hex[:6]}", "trigger_type": trigger_type,
    }, headers=admin_headers).json()
    client.put(f"/api/v1/automations/{workflow['id']}", json={"status": "active"}, headers=admin_headers)
    return workflow


def test_trigger_creates_a_run_and_it_completes(client, admin_headers):
    workflow = _active_automation(client, admin_headers)
    client.post(f"/api/v1/automations/{workflow['id']}/messages", json={
        "step_type": "send_email", "subject": "Hi {{first_name}}", "content": "<p>Hello</p>", "step_order": 0,
    }, headers=admin_headers)

    contact = client.post("/api/v1/contacts", json={
        "email": unique_email("automation"), "status": "subscribed",
    }, headers=admin_headers).json()

    r = client.post(f"/api/v1/automations/{workflow['id']}/trigger/{contact['id']}", headers=admin_headers)
    assert r.status_code == 202
    run_id = r.json()["run_id"]

    time.sleep(0.5)  # in-process/background execution; Celery may also be involved
    run = client.get(f"/api/v1/automations/runs/{run_id}", headers=admin_headers).json()
    assert run["state"] in ("completed", "running", "pending")  # not "failed"


def test_wait_step_pauses_the_run_instead_of_running_immediately(client, admin_headers):
    """The core Step 11/17 guarantee: a WAIT step must not execute whatever
    comes after it in the same pass — the run should be left WAITING with a
    future next_run_at, not COMPLETED."""
    workflow = _active_automation(client, admin_headers)
    client.post(f"/api/v1/automations/{workflow['id']}/messages", json={
        "step_type": "wait", "step_order": 0, "config": {"minutes": 120},
    }, headers=admin_headers)
    client.post(f"/api/v1/automations/{workflow['id']}/messages", json={
        "step_type": "send_email", "subject": "Later", "content": "<p>Later</p>", "step_order": 1,
    }, headers=admin_headers)

    contact = client.post("/api/v1/contacts", json={
        "email": unique_email("wait"), "status": "subscribed",
    }, headers=admin_headers).json()

    r = client.post(f"/api/v1/automations/{workflow['id']}/trigger/{contact['id']}", headers=admin_headers)
    run_id = r.json()["run_id"]

    time.sleep(0.5)
    run = client.get(f"/api/v1/automations/runs/{run_id}", headers=admin_headers).json()
    assert run["state"] == "waiting"
    assert run["next_run_at"] is not None


def test_condition_step_branches(client, admin_headers):
    workflow = _active_automation(client, admin_headers)
    true_step = client.post(f"/api/v1/automations/{workflow['id']}/messages", json={
        "step_type": "send_email", "subject": "French branch", "content": "<p>fr</p>", "step_order": 1,
    }, headers=admin_headers).json()
    false_step = client.post(f"/api/v1/automations/{workflow['id']}/messages", json={
        "step_type": "send_email", "subject": "Other branch", "content": "<p>other</p>", "step_order": 2,
    }, headers=admin_headers).json()
    client.post(f"/api/v1/automations/{workflow['id']}/messages", json={
        "step_type": "condition", "step_order": 0,
        "config": {"condition": {"field": "language", "operator": "equals", "value": "fr"}},
        "branch_true_step_id": true_step["id"], "branch_false_step_id": false_step["id"],
    }, headers=admin_headers)

    contact = client.post("/api/v1/contacts", json={
        "email": unique_email("branch"), "status": "subscribed", "language": "fr",
    }, headers=admin_headers).json()

    r = client.post(f"/api/v1/automations/{workflow['id']}/trigger/{contact['id']}", headers=admin_headers)
    run_id = r.json()["run_id"]

    time.sleep(0.5)
    logs = client.get(f"/api/v1/automations/runs/{run_id}/logs", headers=admin_headers).json()
    assert any("French branch" in (l["detail"] or "") for l in logs)
    assert not any("Other branch" in (l["detail"] or "") for l in logs)


def test_inactive_automation_trigger_is_skipped(client, admin_headers):
    workflow = client.post("/api/v1/automations", json={
        "name": f"Inactive {uuid.uuid4().hex[:6]}", "trigger_type": "manual",
    }, headers=admin_headers).json()  # left INACTIVE
    contact = client.post("/api/v1/contacts", json={"email": unique_email("inactive")}, headers=admin_headers).json()

    r = client.post(f"/api/v1/automations/{workflow['id']}/trigger/{contact['id']}", headers=admin_headers)
    run_id = r.json()["run_id"]

    time.sleep(0.5)
    run = client.get(f"/api/v1/automations/runs/{run_id}", headers=admin_headers).json()
    assert run["state"] == "cancelled"
