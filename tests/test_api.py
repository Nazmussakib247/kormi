import time

import pytest
from fastapi.testclient import TestClient

from app import config
from app.ai.demo import DemoLLM
from app.db import make_session_factory
from app.main import create_app

COMPANY = {"name": "Test IT", "services": "Websites", "auto_send": False}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "correct horse")
    app = create_app(make_session_factory(f"sqlite:///{tmp_path}/api.db"), DemoLLM(delay=0))
    with TestClient(app) as c:
        yield c


@pytest.fixture
def owner(client):
    assert client.post("/api/login", json={"password": "correct horse"}).status_code == 200
    return client


def wait_for(client, run_id, status):
    for _ in range(200):
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] == status:
            return run
        time.sleep(0.05)
    raise AssertionError(f"run is {run['status']}: {run['error']}")


def test_app_does_not_start_without_a_password(monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "")
    with pytest.raises(RuntimeError):
        create_app()


@pytest.mark.parametrize("method, path", [
    ("get", "/api/overview"), ("put", "/api/company"), ("get", "/api/leads"), ("post", "/api/leads"),
    ("post", "/api/leads/import"), ("patch", "/api/leads/1"), ("delete", "/api/leads/1"), ("post", "/api/runs"),
    ("get", "/api/runs/1"), ("post", "/api/runs/1/stop"), ("post", "/api/runs/1/resume"), ("post", "/api/tasks/1/decision"),
    ("get", "/api/memories"), ("delete", "/api/memories/1"),
])
def test_owner_pages_need_a_login(client, method, path):
    assert client.request(method, path, json=None if method in ("get", "delete") else {}).status_code == 401


def test_wrong_password_and_too_many_attempts(client):
    codes = [client.post("/api/login", json={"password": "guess"}).status_code for _ in range(16)]
    assert codes == [401] * 15 + [429]


def test_contact_form_makes_a_lead_and_ignores_bots(owner):
    person = {"person": "Karim", "email": "karim@example.com", "message": "I need a booking website"}
    assert owner.post("/api/contact", json=person).status_code == 200
    owner.post("/api/contact", json={**person, "email": "bot@example.com", "website": "spam"})
    leads = owner.get("/api/leads").json()
    assert [(l["person"], l["source"]) for l in leads] == [("Karim", "contact form")]


def test_import_reports_rows_it_skipped(owner):
    text = "Company,Person,Email,Notes\nShop,Rina,rina@example.com,\"Wants orders, soon\"\nX,,not-an-email,\nShop,,rina@example.com,\n,,,nothing"
    result = owner.post("/api/leads/import", json={"text": text}).json()
    assert result["added"] == 1 and len(result["skipped"]) == 3


def test_goal_needs_a_company_and_only_one_runs_at_a_time(owner):
    goal = {"goal": "Find customers for website work"}
    assert owner.post("/api/runs", json=goal).status_code == 409
    owner.put("/api/company", json=COMPANY)
    owner.post("/api/leads", json={"company": "Shop", "email": "rina@example.com", "notes": "Wants online orders"})
    assert owner.post("/api/runs", json=goal).status_code == 201
    assert owner.post("/api/runs", json=goal).status_code == 409


def test_company_starts_with_its_name(owner):
    assert owner.get("/api/overview").json()["company"]["name"] == "NeXora Technologies"
    assert owner.get("/api/public").json()["name"] == "NeXora Technologies"


def test_whole_demo_run(owner):
    owner.put("/api/company", json=COMPANY)
    owner.post("/api/leads", json={"company": "Shop", "person": "Rina", "email": "rina@example.com",
                                   "notes": "Takes orders on paper and wants to take them online"})
    run_id = owner.post("/api/runs", json={"goal": "Find customers for website work"}).json()["id"]
    run = wait_for(owner, run_id, "waiting_owner")
    task = next(t for t in run["tasks"] if t["status"] == "waiting_owner")
    assert task["agent"] == "sales_executive" and task["version"] == 2

    assert owner.post(f"/api/tasks/{task['id']}/decision", json={"decision": "revise"}).status_code == 409
    assert owner.post(f"/api/tasks/{task['id']}/decision", json={"decision": "approve"}).status_code == 200
    run = wait_for(owner, run_id, "done")
    assert {t["status"] for t in run["tasks"]} == {"approved"}
    emails = [e for t in run["tasks"] for e in t["emails"]]
    assert [(e["status"], e["to_address"]) for e in emails] == [("not_sent", "rina@example.com")]
    accountant = next(t for t in run["tasks"] if t["agent"] == "accountant")
    assert [(u["role"], u["tool"]) for u in accountant["tools"]] == [("worker", "calculator"), ("reviewer", "calculator")]
    memories = owner.get("/api/memories").json()
    assert sorted((m["agent"], m["from_reviewer"]) for m in memories) == [("content_writer", True), ("sales_executive", False), ("sales_executive", True)]
    for m in memories:
        assert owner.delete(f"/api/memories/{m['id']}").status_code == 204
    assert owner.get("/api/memories").json() == []
