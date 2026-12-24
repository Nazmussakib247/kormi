from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import config
from app.db import Company, Lead, Routine, Run, Ticket, make_session_factory
from app.team import routines

NOON = datetime(2026, 12, 24, 12, 0)  # a Thursday


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/r.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT", services="Websites"))
        routines.set_up(db)
    return factory


def switch_on(sessions, key, **changes):
    with sessions() as db:
        r = db.scalar(select(Routine).where(Routine.key == key))
        for name, value in {"active": True, **changes}.items():
            setattr(r, name, value)
        db.commit()


def finish(sessions, status="done"):
    with sessions() as db:
        for run in db.scalars(select(Run)):
            run.status = status
        db.commit()


def test_everything_is_off_at_first_and_set_up_only_once(sessions):
    with sessions() as db:
        routines.set_up(db)
        assert len(db.scalars(select(Routine)).all()) == len(routines.FIRST_ROUTINES)
    assert routines.start_due(sessions, NOON) is None


@pytest.mark.parametrize("when, extra, moment, due", [
    ("daily", {}, NOON, datetime(2026, 12, 24, 9)), ("daily", {}, NOON.replace(hour=8), datetime(2026, 12, 23, 9)),
    ("weekly", {"weekday": 3}, NOON, datetime(2026, 12, 24, 9)), ("weekly", {"weekday": 4}, NOON, datetime(2026, 12, 18, 9)),
    ("weekly", {"weekday": 3}, NOON.replace(hour=8), datetime(2026, 12, 17, 9)),
    ("monthly", {"day": 1}, NOON, datetime(2026, 12, 1, 9)), ("monthly", {"day": 28}, NOON, datetime(2026, 11, 28, 9)),
    ("monthly", {"day": 28}, datetime(2027, 1, 5), datetime(2026, 12, 28, 9)),
])
def test_due_times(when, extra, moment, due):
    assert routines.last_due(Routine(when=when, hour=9, **{"weekday": 0, "day": 1, **extra}), moment) == due


def test_daily_routine_starts_once_a_day_even_after_a_late_start(sessions):
    switch_on(sessions, "follow_up", started_at=NOON - timedelta(days=1))
    assert routines.start_due(sessions, NOON.replace(hour=8)) is None
    assert routines.start_due(sessions, NOON)
    finish(sessions)
    assert routines.start_due(sessions, NOON.replace(hour=20)) is None
    assert routines.start_due(sessions, NOON + timedelta(days=1))


def test_a_routine_missed_on_an_earlier_day_is_not_made_up(sessions):
    switch_on(sessions, "week_report", weekday=2, started_at=NOON - timedelta(days=30))
    assert routines.start_due(sessions, NOON) is None


def test_a_new_ticket_starts_work_once(sessions):
    switch_on(sessions, "tickets")
    assert routines.start_due(sessions, NOON) is None
    with sessions() as db:
        db.add(Ticket(person="Salma", message="The page is broken"))
        db.commit()
    run_id = routines.start_due(sessions, NOON)
    with sessions() as db:
        assert db.get(Run, run_id).routine == "Answer new tickets"
    finish(sessions, "waiting_owner")
    assert routines.start_due(sessions, NOON) is None
    with sessions() as db:
        db.add(Ticket(person="Karim", message="I cannot sign in"))
        db.commit()
    assert routines.start_due(sessions, NOON), "a goal that waits for the owner must not block new tickets"


def test_only_leads_from_the_contact_form_start_work(sessions):
    switch_on(sessions, "new_leads")
    with sessions() as db:
        db.add(Lead(company="Imported", source="added"))
        db.commit()
        assert routines.start_due(sessions, NOON) is None
        db.add(Lead(company="Visitor", source="contact form"))
        db.commit()
    assert routines.start_due(sessions, NOON)


@pytest.mark.parametrize("status", ["planning", "running", "paused"])
def test_one_goal_at_a_time(sessions, status):
    switch_on(sessions, "follow_up", started_at=NOON - timedelta(days=1))
    with sessions() as db:
        db.add(Run(goal="Something else", status=status))
        db.commit()
    assert routines.start_due(sessions, NOON) is None


def test_limit_per_day(sessions, monkeypatch):
    monkeypatch.setattr(config, "MAX_ROUTINES_PER_DAY", 1)
    switch_on(sessions, "tickets")
    for expected in (True, False):
        with sessions() as db:
            db.add(Ticket(person="Salma", message="The page is broken"))
            db.commit()
        assert bool(routines.start_due(sessions, NOON)) is expected
        finish(sessions)


def test_routine_routes(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from app.ai.demo import DemoLLM
    from app.main import create_app
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    with sessions() as db:
        db.add(Ticket(person="Old", message="Asked long ago"))
        db.commit()
    with TestClient(create_app(sessions, DemoLLM(delay=0), start_worker=False)) as web:
        assert web.get("/api/routines").status_code == 401
        web.post("/api/login", json={"password": "a good password"})
        first = web.get("/api/routines").json()["routines"][0]
        assert web.put(f"/api/routines/{first['id']}", json={**first, "active": True}).json()["seen"] == 1
        assert routines.start_due(sessions, NOON) is None, "tickets from before the switch are left alone"
        own = web.post("/api/routines", json={"name": "Clean up", "goal": "Check the list of things for old devices", "when": "monthly", "day": 5}).json()
        assert web.post(f"/api/routines/{own['id']}/start").status_code == 200
        assert web.post(f"/api/routines/{own['id']}/start").status_code == 409
        assert web.delete(f"/api/routines/{first['id']}").status_code == 409 and web.delete(f"/api/routines/{own['id']}").status_code == 204
        assert web.post("/api/routines", json={"name": "Bad", "goal": "A goal that is long enough", "when": "monthly", "day": 31}).status_code == 422
