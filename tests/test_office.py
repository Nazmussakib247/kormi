import json
import threading
from datetime import date, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

from app import config
from app.ai.demo import DemoLLM
from app.ai.llm import LLM, Brain, LLMError, parse_json
from app.db import AIProvider, Company, Email, Invoice, MoneyEntry, Post, Run, Staff, Thing, Ticket, make_session_factory
from app.main import create_app
from app.office import books
from app.office.books import InvoiceIn, Line, MoneyIn
from app.team import sandbox
from app.team.agents import AGENTS
from app.team.engine import Action, Engine, Review, owner_decision, send_queued_emails
from app.team.picture import Picture, draw
from tests.test_engine import GOOD, REPORT, load, plan, start, use, work

TODAY = date.today()


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/office.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT", services="Websites"))
        db.commit()
    return factory


@pytest.fixture
def web(sessions, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    monkeypatch.setattr(config, "LLM_PAUSE", 0)
    with TestClient(create_app(sessions, start_worker=False)) as client:
        client.post("/api/login", json={"password": "a good password"})
        yield client


class Service:
    """A small web server that behaves like an AI service or a webhook."""

    def __init__(self):
        self.requests, self.answers = [], {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or "null")
                path = self.path.split("?")[0]
                outer.requests.append((path, dict(self.headers), body))
                result = outer.answers.get(path, (404, {}))
                code, data = result(body) if callable(result) else result
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def service():
    s = Service()
    yield s
    s.server.shutdown()


GOOD_ANSWER = json.dumps({"approved": True, "score": 9, "feedback": "Good work"})
CHAT = {"choices": [{"message": {"content": GOOD_ANSWER}}]}


# AI services

def save_ai(web, url, **changes):
    return web.post("/api/ai", json={"name": "Mine", "kind": "openai", "url": url, "key": "secret-key-1", "model": "small", **changes})


def test_any_openai_style_service_can_be_added_tested_and_used(web, sessions, service):
    service.answers = {"/v1/models": (200, {"data": [{"id": "small"}, {"id": "big"}]}), "/v1/chat/completions": (200, CHAT)}
    assert web.get("/api/overview").json()["demo"] is True
    assert web.post("/api/ai/models", json={"kind": "openai", "url": service.url, "key": "secret-key-1"}).json() == {"models": ["big", "small"]}
    saved = save_ai(web, service.url).json()
    assert web.post(f"/api/ai/{saved['id']}/test").json()["ok"] is True
    assert web.get("/api/overview").json()["demo"] is False
    path, headers, body = service.requests[-1]
    assert headers["Authorization"] == "Bearer secret-key-1" and body["model"] == "small"
    assert LLM(pause=0, sessions=sessions).ask("worker", "s", "p", Review).score == 9


def test_a_saved_key_is_unreadable_and_never_sent_back(web, sessions):
    save_ai(web, "https://example.com/v1")
    assert "secret-key-1" not in web.get("/api/ai").text
    with sessions() as db:
        assert "secret-key-1" not in db.scalar(select(AIProvider)).key


def test_a_saved_key_is_not_sent_to_another_address(web, service):
    saved = save_ai(web, "https://example.com/v1").json()
    service.answers = {"/v1/models": (200, {"data": []})}
    web.post("/api/ai/models", json={"kind": "openai", "url": service.url, "provider_id": saved["id"]})
    assert "Authorization" not in service.requests[-1][1]
    changed = {"name": "Mine", "kind": "openai", "url": service.url, "model": "small"}
    assert web.put(f"/api/ai/{saved['id']}", json=changed).status_code == 422


def test_claude_and_gemini_have_their_own_format(web, service):
    service.answers = {"/v1/messages": (200, {"content": [{"type": "text", "text": GOOD_ANSWER}]}),
                       "/v1/models/flash:generateContent": (200, {"candidates": [{"content": {"parts": [{"text": GOOD_ANSWER}]}}]})}
    claude = save_ai(web, service.url, kind="anthropic").json()
    assert web.post(f"/api/ai/{claude['id']}/test").json()["ok"]
    headers = {k.lower(): v for k, v in service.requests[-1][1].items()}
    assert headers["x-api-key"] == "secret-key-1" and headers["anthropic-version"]
    gemini = save_ai(web, service.url, kind="gemini", model="flash").json()
    assert web.post(f"/api/ai/{gemini['id']}/test").json()["ok"]


def test_a_model_without_json_mode_still_works(web, service):
    service.answers = {"/v1/chat/completions": lambda body: (400, {}) if "response_format" in body else (200, {"choices": [{"message": {"content": f"Sure! {GOOD_ANSWER} Done."}}]})}
    saved = save_ai(web, service.url).json()
    assert web.post(f"/api/ai/{saved['id']}/test").json()["ok"]


@pytest.mark.parametrize("code, words", [(401, "key was refused"), (404, "model name"), (429, "used up")])
def test_problems_are_explained(web, service, code, words):
    service.answers = {"/v1/chat/completions": (code, {})}
    saved = save_ai(web, service.url).json()
    result = web.post(f"/api/ai/{saved['id']}/test").json()
    assert result["ok"] is False and words in result["message"]


def test_next_service_takes_over_when_the_first_fails(sessions, web, service):
    service.answers = {"/v1/chat/completions": lambda body: (200, CHAT) if body["model"] == "second" else (401, {})}
    save_ai(web, service.url, model="first")
    save_ai(web, service.url, model="second")
    assert LLM(pause=0, sessions=sessions).ask("worker", "s", "p", Review).approved


def test_roles_and_order_decide_who_works_and_who_reviews(sessions, web):
    a = save_ai(web, "https://a.example/v1", name="A").json()
    save_ai(web, "https://b.example/v1", name="B")
    save_ai(web, "https://c.example/v1", name="C", role="reviewer")
    llm = LLM(pause=0, sessions=sessions)
    names = lambda role: [p.name for p in llm.order(role)]
    assert names("worker") == ["A", "B", "C"] and names("reviewer") == ["C", "B", "A"]
    web.put(f"/api/ai/{a['id']}", json={"name": "A", "kind": "openai", "url": "https://a.example/v1", "model": "small", "active": False})
    assert names("worker") == ["B", "C"]


def test_a_demo_goal_never_turns_into_a_real_one(sessions):
    brain = Brain(LLM([object()], pause=0), DemoLLM(delay=0))
    assert brain.demo is False
    assert brain.for_run(Run(demo=True)) is brain.canned and brain.for_run(Run(demo=False)) is brain.real


def test_json_is_found_inside_other_text():
    assert parse_json('Here you go:\n{"a": {"b": 1}}\nBye') == {"a": {"b": 1}}


# Records

def money(direction, amount, category="Hosting", day=TODAY, receipt=False):
    return MoneyEntry(day=day, direction=direction, amount=Decimal(amount), category=category, receipt=receipt)


def test_summary_adds_up_exactly(sessions):
    with sessions() as db:
        db.add_all([money("in", "0.10"), money("in", "0.20"), money("out", "100.05", receipt=True), money("out", "49.95", "Tea"),
                    money("in", "1000", day=TODAY.replace(day=1) - timedelta(days=3)),
                    Staff(name="Rafi", job="Developer", pay=30000), Staff(name="Old", job="Developer", pay=9, active=False),
                    Thing(name="Domain", kind="hosting", renews_on=TODAY + timedelta(days=10), cost=1200), Thing(name="Cable", kind="supply", quantity=3, reorder_at=5)])
        db.commit()
        s = books.summary(db)
        assert (s["came_in"], s["went_out"], s["result"], s["spent_without_receipt"]) == (0.3, 150, -149.7, 49.95)
        assert s["balance_at_end_of_month"] == 850.3 and s["monthly_salaries"] == 30000 and s["people"] == 1
        assert s["renewals_in_45_days"][0]["name"] == "Domain" and s["low_stock"][0]["name"] == "Cable"


@pytest.mark.parametrize("month, first, after", [("2026-12", date(2026, 12, 1), date(2027, 1, 1)), ("2027-02", date(2027, 2, 1), date(2027, 3, 1))])
def test_month_ends(month, first, after):
    assert books.month_range(month) == (first, after)


def test_invoice_from_draft_to_paid(web):
    body = {"customer": "Khulna Dental", "lines": [{"name": "Website", "quantity": 1, "price": 25000}, {"name": "Support", "quantity": 3, "price": "2000.50"}]}
    invoice = web.post("/api/invoices", json=body).json()
    assert (invoice["number"], invoice["total"], invoice["status"]) == ("NX-0001", 31001.5, "draft")
    pay = lambda amount: web.post(f"/api/invoices/{invoice['id']}/payment", json={"amount": amount})
    assert pay(12500).json()["still_due"] == 18501.5
    assert pay(20000).status_code == 409
    assert web.patch(f"/api/invoices/{invoice['id']}", json={"status": "cancelled"}).status_code == 409
    assert pay("18501.50").json()["status"] == "paid"
    entries = web.get("/api/records/money").json()
    assert sum(e["amount"] for e in entries) == 31001.5
    assert web.delete(f"/api/records/money/{entries[0]['id']}").status_code == 409


def test_records_can_be_added_changed_and_deleted(web):
    samples = {"money": {"day": "2026-12-01", "direction": "out", "category": "Tea", "amount": 120}, "staff": {"name": "Rafi", "job": "Developer", "pay": 30000},
               "things": {"name": "Laptop", "kind": "device", "quantity": 4}, "projects": {"name": "Clinic site", "status": "running"}}
    for name, data in samples.items():
        item = web.post(f"/api/records/{name}", json=data).json()
        changed = web.put(f"/api/records/{name}/{item['id']}", json={**data, "note": "Changed"})
        assert changed.json()["note"] == "Changed"
        assert web.delete(f"/api/records/{name}/{item['id']}").status_code == 204 and web.get(f"/api/records/{name}").json() == []
    assert web.post("/api/records/money", json={**samples["money"], "amount": -5}).status_code == 422
    assert web.get("/api/records/ai_providers").status_code == 404


def test_pay_is_only_shown_to_those_who_need_it(sessions):
    with sessions() as db:
        db.add(Staff(name="Rafi", job="Developer", pay=30000))
        db.commit()
        assert "30000" in books.search(db, "salaries") and "30000" not in books.search(db, "staff") and "Rafi" in books.search(db, "staff")
    can = {k for k, a in AGENTS.items() if "salaries" in a.records}
    assert can == {"cfo", "chro", "hr_manager", "payroll_officer", "finance_manager", "accountant", "audit_manager", "internal_auditor"}
    _, llm, run_id = start(sessions, plan(("recruiter", [])), use("read_records", table="salaries"), work(), GOOD, REPORT)
    assert "you may read these tables: staff" in llm.asked[2][2] and "30000" not in llm.asked[2][2]


def test_accountant_makes_an_invoice_and_the_app_does_the_sum(sessions):
    bill = Action(type="make_invoice", invoice=InvoiceIn(customer="Khulna Dental", lines=[Line(name="Website", quantity=1, price=25000), Line(name="Support", quantity=3, price=2000)]))
    count = use("calculator", expression="25000 + 3*2000")
    from tests.departments.common import type_step
    _, _, run_id = start(sessions, plan(("accountant", [])), use("book_summary"), count, work("The invoice is for 31000 taka.", [bill]),
                         type_step("calculator", expression="25000 + 6000"), GOOD, REPORT)
    db, run, _ = load(sessions, run_id)
    assert run.status == "done", run.error
    invoice = db.scalar(select(Invoice))
    assert books.total(invoice) == 31000 and invoice.status == "draft"


# Tickets

def ticket(sessions, **changes):
    with sessions() as db:
        item = Ticket(**{**dict(person="Salma", email="salma@example.com", message="The order page shows an error"), **changes})
        db.add(item)
        db.commit()
        return item.id


def test_contact_form_makes_a_ticket_when_someone_needs_help(web):
    form = {"person": "Salma", "email": "salma@example.com", "message": "The page is broken", "topic": "help"}
    assert web.post("/api/contact", json=form).status_code == 200
    assert [t["person"] for t in web.get("/api/tickets").json()] == ["Salma"] and web.get("/api/leads").json() == []
    assert web.get("/api/overview").json()["open_tickets"] == 1


def test_a_reply_waits_for_the_owner_and_then_goes_out_once(sessions):
    number = ticket(sessions)
    reply = Action(type="reply_ticket", ticket_id=number, body="Hello Salma, sorry about the error. We look at it today.")
    engine, llm, run_id = start(sessions, plan(("call_center_agent", [])), use("read_records", table="tickets", query="open"), work("One reply to Salma.", [reply]), GOOD)
    db, run, (task,) = load(sessions, run_id)
    assert "The order page shows an error" in llm.asked[2][2] and "The order page shows an error" in llm.asked[3][2]
    assert run.status == "waiting_owner" and "1 reply is approved" in task.owner_reason
    owner_decision(db, engine, task, "approve")
    sent = []
    for _ in range(2):
        send_queued_emails(sessions, lambda *a: sent.append(a))
    assert [s[0] for s in sent] == ["salma@example.com"]
    with sessions() as db:
        assert db.get(Ticket, number).status == "answered"


@pytest.mark.parametrize("change, body, problem", [
    ({"status": "closed"}, "Hello Salma, we look at it today.", "not open"), ({}, "Hello [Name], we look at it today.", "placeholder"), ({}, "Ok", "too short"),
])
def test_bad_replies_are_stopped(sessions, change, body, problem):
    number = ticket(sessions, **change)
    _, _, run_id = start(sessions, plan(("technical_support", [])), work("One reply to Salma.", [Action(type="reply_ticket", ticket_id=number, body=body)]))
    assert problem in load(sessions, run_id)[1].error


# Posts and pictures

def test_post_with_picture_is_made_and_published(sessions, web, service, monkeypatch):
    post = Action(type="publish_post", body="Your phone rings while you treat a patient.", picture=Picture(headline="Book online. Skip the call.", button="Write to us"))
    _, _, run_id = start(sessions, plan(("content_writer", [])), work("One post for clinics.", [post]), GOOD, REPORT)
    assert load(sessions, run_id)[1].status == "done"
    item = web.get("/api/posts").json()["posts"][0]
    assert item["picture"]["headline"] == "Book online. Skip the call." and item["status"] == "ready"
    assert web.post(f"/api/posts/{item['id']}/publish", json={}).status_code == 409
    monkeypatch.setattr(config, "PUBLISH_WEBHOOK", service.url + "/hook")
    assert web.post(f"/api/posts/{item['id']}/publish", json={"png": "aGk="}).status_code == 502
    service.answers = {"/v1/hook": (200, {})}
    assert web.post(f"/api/posts/{item['id']}/publish", json={"png": "aGk="}).json()["status"] == "published"
    assert service.requests[-1][2]["text"].startswith("Your phone rings") and service.requests[-1][2]["picture_base64"] == "aGk="
    assert web.post(f"/api/posts/{item['id']}/publish", json={"png": "aGk="}).status_code == 409


def test_picture_text_cannot_break_out(web):
    svg = draw(Picture(headline="<script>alert(1)</script> & more"), "A & B")
    assert "<script" not in svg and "&lt;script&gt;" in svg
    answer = web.get("/api/picture", params={"headline": "হ্যালো ক্লিনিক", "style": "leaf"})
    assert answer.headers["content-type"].startswith("image/svg+xml") and "হ্যালো" in answer.text
    assert web.get("/api/picture", params={"headline": "x" * 200}).status_code == 422


# Code

@pytest.mark.parametrize("code, fine, says", [
    ("print(sum([1, 2, 3]))", True, "6"), ("assert 1 == 2, 'wrong'", False, "wrong"), ("while True:\n    pass", False, "time limit"),
    ("print(open('/etc/passwd').read())", False, "Permission"), ("import subprocess", False, "subprocess"), ("import socket", False, "socket"),
    ("x = 'a' * 10**10", False, "memory"), ("def f(:", False, ""),
])
def test_sandbox(code, fine, says):
    result, ok = sandbox.run(code)
    assert ok is fine and says in result


# Access

def test_new_pages_need_a_login(sessions, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    with TestClient(create_app(sessions, DemoLLM(delay=0), start_worker=False)) as client:
        for method, path in [("get", "/api/ai"), ("post", "/api/ai"), ("post", "/api/ai/models"), ("post", "/api/ai/1/test"), ("get", "/api/books/summary"),
                             ("get", "/api/records/staff"), ("post", "/api/records/money"), ("get", "/api/invoices"), ("post", "/api/invoices/1/payment"),
                             ("get", "/api/tickets"), ("get", "/api/posts"), ("post", "/api/posts/1/publish"), ("get", "/api/picture?headline=Hello")]:
            assert client.request(method, path, json=None if method == "get" else {}).status_code == 401, path
        assert client.get("/invoice/1", follow_redirects=False).status_code == 307


def test_older_email_table_gets_its_new_column(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    make_session_factory(url)
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("ALTER TABLE emails DROP COLUMN ticket_id"))
    engine.dispose()
    with make_session_factory(url)() as db:
        assert db.scalars(select(Email)).all() == []
