import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config
from app.ai.demo import DemoLLM
from app.db import Company, Email, Lead, make_session_factory
from app.guests import ALLOWED
from app.main import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    monkeypatch.setattr(config, "DEMO_FOR_VISITORS", True)
    monkeypatch.setattr(config, "PUBLISH_WEBHOOK", "http://127.0.0.1:9/hook")
    sessions = make_session_factory(f"sqlite:///{tmp_path}/own.db")
    with sessions() as db:
        db.add_all([Company(id=1, name="Real company", services="Secret plans"), Lead(company="Real customer", email="real@example.com")])
        db.commit()
    llm = DemoLLM(delay=0)
    llm.guest_delay = 0
    built = create_app(sessions, llm, start_worker=False)
    built.state.sessions = sessions
    return built


def visitor(app):
    client = TestClient(app)
    assert client.post("/api/demo").status_code == 200
    return client


def test_demo_is_closed_unless_switched_on(app, monkeypatch):
    monkeypatch.setattr(config, "DEMO_FOR_VISITORS", False)
    client = TestClient(app)
    assert client.post("/api/demo").status_code == 404 and client.get("/api/overview").status_code == 401
    assert client.get("/api/public").json()["demo"] is False


def test_visitor_sees_samples_and_nothing_real(app):
    client = visitor(app)
    everything = "".join(client.get(p).text for p in ("/api/overview", "/api/leads", "/api/records/staff", "/api/tickets", "/api/invoices"))
    assert "Rina Fashion" in everything and "Real" not in everything and "Secret plans" not in everything
    assert client.get("/api/overview").json()["guest"] is True
    waiting = [r for r in client.get("/api/overview").json()["runs"] if r["waiting"]]
    assert waiting, "the visitor should find something to decide"


def test_what_a_visitor_changes_stays_with_that_visitor(app):
    first, second = visitor(app), visitor(app)
    first.post("/api/leads", json={"company": "Only here"})
    first.put("/api/company", json={"name": "Changed", "services": "Changed"})
    assert "Only here" in first.get("/api/leads").text and "Only here" not in second.get("/api/leads").text
    with app.state.sessions() as db:
        assert db.get(Company, 1).name == "Real company" and [l.company for l in db.scalars(select(Lead))] == ["Real customer"]


def test_a_visitor_can_finish_a_goal_and_nothing_leaves(app):
    client = visitor(app)
    run_id = client.get("/api/overview").json()["runs"][0]["id"]
    run = client.get(f"/api/runs/{run_id}").json()
    task = next(t for t in run["tasks"] if t["status"] == "waiting_owner")
    assert client.post(f"/api/tasks/{task['id']}/decision", json={"decision": "approve"}).status_code == 200
    post = client.get("/api/posts").json()
    assert post["webhook"] is False
    assert client.post(f"/api/posts/{post['posts'][0]['id']}/publish", json={"png": "aGk="}).status_code == 409
    run = client.get(f"/api/runs/{run_id}").json()
    assert all(e["status"] == "not_sent" for t in run["tasks"] for e in t["emails"])


def test_everything_not_on_the_list_is_closed(app):
    client = visitor(app)
    open_to_all = {"/api/login", "/api/logout", "/api/demo", "/api/contact", "/api/public"}
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        if not path.startswith("/api/") or path in open_to_all or path.startswith("/api/call/") or path in ("/api/call", "/api/calls/look"):
            continue
        real = path
        for name in ("lead_id", "memory_id", "run_id", "task_id", "item_id", "invoice_id", "ticket_id", "post_id", "provider_id", "routine_id", "document_id", "call_id", "candidate_id", "job_id", "pull_id"):
            real = real.replace("{%s}" % name, "1")
        real = real.replace("{name}", "staff")
        assert "{" not in real, path
        if not ALLOWED.match(real):
            for method in map(str.upper, methods):
                assert client.request(method, real, json={} if method in ("POST", "PUT", "PATCH") else None).status_code == 403, (method, real)
                checked += 1
    assert checked >= 12
    for path in ("/api/ai", "/api/ai/models", "/api/telegram", "/api/connections", "/api/map/search", "/api/leads/import", "/api/leads/1/../../ai"):
        assert not ALLOWED.match(path)


def test_old_and_too_many_visitors_are_cleared(app, monkeypatch):
    monkeypatch.setattr(config, "MAX_GUESTS", 2)
    clients = [visitor(app) for _ in range(3)]
    assert [c.get("/api/overview").status_code for c in clients] == [401, 200, 200]
    monkeypatch.setattr(config, "GUEST_MINUTES", 0)
    time.sleep(0.01)
    visitor(app)
    assert clients[2].get("/api/overview").status_code == 401


def test_owner_login_replaces_a_visit_and_forms_go_to_the_real_company(app):
    client = visitor(app)
    client.post("/api/contact", json={"person": "New", "email": "new@example.com", "message": "I want a website"})
    assert "new@example.com" not in client.get("/api/leads").text
    client.post("/api/login", json={"password": "a good password"})
    assert client.get("/api/overview").json()["guest"] is False and "new@example.com" in client.get("/api/leads").text
    with app.state.sessions() as db:
        assert db.scalars(select(Email)).all() == []
