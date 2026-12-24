from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config
from app.ai.demo import DemoLLM
from app.ai.llm import LLMError
from app.db import Call, Company, Ticket, make_session_factory, now
from app.main import create_app
from app.office import calls, documents
from app.office.calls import CallReply
from tests.test_engine import FakeLLM


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/c.db")
    with factory() as db:
        db.add(Company(id=1, name="NeXora", services="Websites", facts="A small website costs 25,000 taka."))
        documents.add_text(db, "Support terms", "Support is open from Sunday to Thursday.", "public")
        documents.add_text(db, "Salary plan", "Support staff salary goes up by 10 percent.", "management")
        db.commit()
    return factory


@pytest.fixture
def app(sessions, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    return create_app(sessions, DemoLLM(delay=0), start_worker=False)


def reply(text, **more):
    return CallReply(reply=text, summary="Asks about a website.", **more)


def talk(sessions, *turns, language="English"):
    """turns are pairs of what the caller says and what the model answers."""
    llm = FakeLLM(*[a for _, a in turns])
    with sessions() as db:
        call = calls.start(db, language)
        said = [calls.say(db, llm, call, text) for text, _ in turns]
        return said, llm, call.id


def test_a_call_becomes_a_ticket(sessions):
    said, llm, call_id = talk(
        sessions, ("How much is a website?", reply("A small website costs 25000 taka.")),
        ("I am Rina, 01700000004, rina@example.com. Thanks, bye", reply("Thank you Rina, goodbye.", person="Rina", phone="01700000004", email="rina@example.com", finished=True)),
    )
    assert [s["finished"] for s in said] == [False, True]
    db = sessions()
    call, ticket = db.get(Call, call_id), db.scalar(select(Ticket))
    assert call.status == "ended" and call.ticket_id == ticket.id
    assert (ticket.person, ticket.email, ticket.status) == ("Rina", "rina@example.com", "open")
    for part in ("Asks about a website.", "01700000004", "Caller: How much is a website?", "Agent: A small website costs 25000 taka."):
        assert part in ticket.message
    assert "AI assistant" in call.lines[0]["text"] and "AI assistant" in llm.asked[0][1]


def test_callers_only_hear_public_things(sessions):
    _, llm, _ = talk(sessions, ("When is support open and what is the support salary?", reply("From Sunday to Thursday.")))
    assert "Sunday to Thursday" in llm.asked[0][2] and "10 percent" not in llm.asked[0][2]


def test_invented_numbers_are_never_spoken(sessions):
    said, _, call_id = talk(sessions, ("How much is a shop?", reply("An online shop costs 40,000 taka.")))
    assert said[0]["reply"] == calls.WORDS["English"]["sorry"]
    said, _, _ = talk(sessions, ("একটা ওয়েবসাইটের দাম কত?", reply("দাম ২৫,০০০ টাকা।")), language="Bangla")
    assert said[0]["reply"] == "দাম ২৫,০০০ টাকা।"


def test_the_call_goes_on_when_the_ai_service_is_down(sessions):
    said, _, call_id = talk(sessions, ("Hello?", LLMError("down", temporary=True)), ("Call me on 01700000000", LLMError("down", temporary=True)))
    assert not said[1]["finished"]
    with sessions() as db:
        calls.finish(db, db.get(Call, call_id))
        db.commit()
        assert "Call me on 01700000000" in db.scalar(select(Ticket)).message


def test_a_call_ends_after_twenty_turns(sessions, monkeypatch):
    monkeypatch.setattr(calls, "MAX_TURNS", 2)
    said, llm, _ = talk(sessions, ("One", reply("Yes?")), ("Two", reply("Goodbye.")))
    assert said[1]["finished"] and "last turn" in llm.asked[1][2]


def test_forgotten_calls_become_tickets_and_silent_ones_do_not(sessions):
    talk(sessions, ("The site is down", reply("I tell the team.")))
    with sessions() as db:
        calls.start(db, "English")
        calls.close_old(sessions)
        assert db.scalar(select(Ticket)) is None
        for call in db.scalars(select(Call)):
            call.changed_at = now() - timedelta(minutes=11)
        db.commit()
    calls.close_old(sessions)
    calls.close_old(sessions)
    db = sessions()
    assert {c.status for c in db.scalars(select(Call))} == {"ended"} and len(db.scalars(select(Ticket)).all()) == 1


def test_web_page_is_closed_until_the_owner_opens_it(app, monkeypatch):
    caller, owner = TestClient(app), TestClient(app)
    assert caller.post("/api/call", json={}).status_code == 404 and caller.get("/api/public").json()["calls"] is False
    owner.post("/api/login", json={"password": "a good password"})
    assert owner.post("/api/call", json={}).status_code == 200, "the owner can try it first"
    owner.put("/api/phone", json={"on": True})
    call = caller.post("/api/call", json={"language": "English"}).json()
    assert caller.post(f"/api/call/{call['key']}/say", json={"text": "How much does a small website cost?"}).json()["reply"] == "A small website costs 25,000 taka."
    assert caller.post("/api/call/nothing/say", json={"text": "Hello"}).status_code == 404
    assert "Thank you" in caller.post(f"/api/call/{call['key']}/end").json()["reply"]
    assert caller.post(f"/api/call/{call['key']}/say", json={"text": "More"}).status_code == 409
    listed = owner.get("/api/calls").json()
    assert listed[0]["ticket_id"] and "key" not in listed[0] and caller.get("/api/calls").status_code == 401
    monkeypatch.setattr(config, "MAX_WEB_CALLS_PER_DAY", 2)
    assert caller.post("/api/call", json={}).status_code == 429


def test_calls_from_another_voice_agent(app, sessions):
    owner, robot = TestClient(app), TestClient(app)
    body = {"call_id": "abc", "person": "Hasan", "phone": "01700000004", "email": "not an email", "summary": "Wants a booking site.",
            "transcript": [{"role": "agent", "message": "Hello"}, {"role": "user", "message": "I want a booking site"}]}
    assert robot.post("/api/calls", json=body).status_code == 401
    owner.post("/api/login", json={"password": "a good password"})
    key = owner.post("/api/phone/key").json()["key"]
    robot.headers["Authorization"] = f"Bearer {key}"
    first = robot.post("/api/calls", json=body)
    assert first.status_code == 201 and robot.post("/api/calls", json=body).json() == first.json()
    db = sessions()
    ticket = db.scalars(select(Ticket)).all()
    assert len(ticket) == 1 and ticket[0].person == "Hasan" and ticket[0].email == "" and "Caller: I want a booking site" in ticket[0].message
    assert robot.post("/api/calls", json={"person": "X"}).status_code == 422
    seen = robot.post("/api/calls/look", json={"question": "support open salary"}).text
    assert "Sunday to Thursday" in seen and "10 percent" not in seen and "25,000" in seen
    assert robot.get("/api/leads").status_code == 401, "the key opens nothing else"
    assert key not in owner.get("/api/connections").text and owner.get("/api/connections").json()["calls"]["has_key"]
    owner.post("/api/phone/key")
    assert robot.post("/api/calls", json=body).status_code == 401, "a new key closes the old one"


def test_visitor_calls_the_sample_company(app, sessions, monkeypatch):
    monkeypatch.setattr(config, "DEMO_FOR_VISITORS", True)
    guest = TestClient(app)
    guest.post("/api/demo")
    call = guest.post("/api/call", json={}).json()
    guest.post(f"/api/call/{call['key']}/say", json={"text": "When is support open?"})
    guest.post(f"/api/call/{call['key']}/end")
    assert len(guest.get("/api/calls").json()) >= 1 and sessions().scalar(select(Call)) is None


