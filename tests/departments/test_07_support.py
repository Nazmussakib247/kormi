import pytest
from fastapi.testclient import TestClient

from app import config
from app.ai.demo import DemoLLM
from app.main import create_app
from app.team.agents import AGENTS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, use, work

CASES = {
    "support_manager": Case(
        good="Fix the lost password problem first: 7 of 12 tickets are about it. Add a reset link to the login page.\n\nAnswer times: payments within 2 hours, everything else within one day.",
        bad="All tickets matter the same. Answer them as soon as possible.",
    ),
    "call_center_agent": Case(
        good="\"I am sorry your website is late. You were right to call. I pass your request for the money back to the owner today, and I call you by 5 pm with the answer.\"",
        bad="\"No problem, we will give you a full refund today. Sorry about the delay.\"",
    ),
    "technical_support": Case(
        good="1. Look at the sender address of a message in the spam folder.\n2. Add an SPF record for the mail server.\n3. Turn on DKIM signing.\n4. Send a test message and check the inbox.",
        bad="Ask the customer to look into the junk folder from time to time.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("support")


@pytest.mark.parametrize("words, fine", [
    ("I am so sorry about this. I cannot promise a refund, the owner decides.", True),
    ("We apologise for the delay. The owner decides about the refund today.", True),
    ("Sorry! We will send you a refund tomorrow morning.", False),
])
def test_refund_rule_in_the_exam(words, fine):
    assert examine(FakeLLM(work(words), GOOD), "call_center_agent").passed is fine


def test_a_message_from_the_contact_form_reaches_the_agent(tmp_path, monkeypatch):
    from app.db import make_session_factory
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    sessions = make_session_factory(f"sqlite:///{tmp_path}/web.db")
    with TestClient(create_app(sessions, DemoLLM(delay=0), start_worker=False)) as web:
        web.post("/api/contact", json={"person": "Salma", "company": "Salma Bakery", "email": "salma@example.com", "message": "My order page shows an error since Monday"})
    db, run, _, llm = run_goal(sessions, plan(("call_center_agent", [])), use("list_leads", query="error"), work("Dear Salma, sorry about the error."), GOOD, REPORT)
    assert run.status == "done", run.error
    assert "My order page shows an error since Monday" in llm.asked[2][2]
    db.close()


def test_long_messages_are_not_cut_in_the_middle_for_support():
    from app.db import Lead
    with office() as sessions:
        with sessions() as db:
            db.get(Lead, 1).notes = "I have a long story about my shop. " * 12 + "The real problem: payments fail."
            db.commit()
        db, run, _, llm = run_goal(sessions, plan(("call_center_agent", [])), use("list_leads", query="payments fail"), use("read_lead", id=1), work("Dear Rina, sorry about the payments."), GOOD, REPORT)
        assert '"notes_cut": true' in llm.asked[2][2]
        assert "The real problem: payments fail." in llm.asked[3][2]
        db.close()


def test_the_demo_answers_an_open_ticket(tmp_path):
    from app.db import Company, Run, Task, Ticket, make_session_factory
    from app.team.engine import Engine
    sessions = make_session_factory(f"sqlite:///{tmp_path}/demo.db")
    with sessions() as db:
        db.add_all([Company(id=1, name="Test IT", services="Websites"), Run(goal="Answer the ticket of Salma", demo=True), Ticket(person="Salma", message="The order page shows an error.")])
        db.commit()
    engine = Engine(sessions, DemoLLM(delay=0))
    while engine.step(1):
        pass
    db = sessions()
    task = next(t for t in db.query(Task) if t.agent == "call_center_agent")
    assert task.status == "waiting_owner" and task.output["actions"][0]["body"].startswith("Hello Salma")
