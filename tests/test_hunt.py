from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config
from app.ai.demo import DemoLLM
from app.db import Company, Lead, Place, Run, Task, get_company, make_session_factory, now
from app.leads import hunt, places, world
from app.main import create_app
from app.team.engine import Action, Engine, why_not_message
from tests.test_engine import GOOD, REPORT, FakeLLM, load, work


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/h.db")
    with factory() as db:
        db.add(Company(id=1, name="NeXora", services="Websites"))
        db.commit()
    return factory


class Map:
    """Every search finds some new shops around the point that was asked for."""

    def __init__(self, count=3, broken=False):
        self.queries, self.count, self.broken, self.number = [], count, broken, 0

    def __call__(self, query):
        self.queries.append(query)
        if self.broken:
            raise places.PlacesError("busy")
        out = []
        for _ in range(self.count):
            self.number += 1
            out.append({"type": "node", "id": self.number, "lat": 1, "lon": 1, "tags": {"name": f"Shop {self.number}", "phone": f"+44 7400 {123000 + self.number}"}})
        return out


def switch_on(db, countries=(), kinds=("dentist", "gym"), per_day=20):
    return hunt.change(db, True, list(countries), list(kinds), per_day)


def go(db, fake, times=1):
    done = []
    for _ in range(times):
        hunt.get(db).next_at = None
        db.commit()
        done.append(hunt.step(db, fake))
    return done


@pytest.mark.parametrize("text, name, country", [
    ("Berlin", "Berlin", "DE"), ("paris", "Paris", "FR"), ("Paris, USA", "Paris", "US"), ("London, Canada", "London", "CA"), ("Sao Paulo", "São Paulo", "BR"),
    ("New York, United States", "New York City", "US"), ("বার্লিন", "Berlin", "DE"), ("Dhaka", "Dhaka", "BD"), ("খুলনা, বাংলাদেশ", "খুলনা", "BD"), ("Kolkata, India", "Kolkata", "IN"),
    ("Dubai, UAE", "Dubai", "AE"),
])
def test_cities_all_over_the_world_are_known(sessions, text, name, country):
    with sessions() as db:
        city = places.find_city(db, text)
        assert (city.name, city.country) == (name, country)


def test_the_tour_takes_turns_between_countries():
    whole = world.tour()
    assert len(whole) > 30000 and len({c.country for c in whole[:200]}) == 200
    some = world.tour(("BD", "GB"))
    assert {c.country for c in some[:2]} == {"BD", "GB"} and {c.name for c in some[:4]} >= {"Dhaka", "London"}


def test_every_city_gets_every_kind_once(sessions, monkeypatch):
    monkeypatch.setattr(world, "tour", lambda chosen=(): world.load()[0][:3])
    with sessions() as db:
        switch_on(db, kinds=("dentist", "gym", "cafe"), per_day=100)
        done = go(db, Map(1), 9)
        assert len({(s.city, s.kind) for s in done}) == 9
        assert len({s.city for s in done[:3]}) == 3
        assert go(db, Map(1)) == [None] and "Every place you chose is searched" in hunt.get(db).note
        hunt.get(db).started_at = now() - timedelta(days=61)
        assert go(db, Map(1))[0] is not None


def test_it_is_off_until_the_owner_switches_it_on(sessions):
    fake = Map()
    with sessions() as db:
        assert hunt.step(db, fake) is None and fake.queries == []


def test_found_leads_wait_for_the_owner_with_their_country(sessions):
    fake = Map(2)
    with sessions() as db:
        switch_on(db, ["GB"])
        step = go(db, fake)[0]
        assert (step.city, step.country, step.found, step.added) == ("London", "GB", 2, 2)
        assert '[!"website"]' in fake.queries[0] and "phone" in fake.queries[0] and "51.5" in fake.queries[0]
        lead = db.scalar(select(Lead))
        assert (lead.status, lead.country, lead.address, lead.source) == ("found", "GB", "London, United Kingdom", "map")
        assert why_not_message(lead) == "the owner has not accepted this lead yet"


def test_only_new_shops_that_can_be_reached(sessions):
    shops = [
        {"name": "No contact"}, {"name": "Has a site", "phone": "+44 7400 123401", "website": "https://x.example"}, {"name": "Same number", "phone": "0044 7400 123402"},
        {"name": "Branch 1", "phone": "+44 7400 123403"}, {"name": "Branch 2", "phone": "+447400123403"}, {"name": "By email", "email": "HI@shop.example"},
    ]
    fake = lambda query: [{"type": "node", "id": i, "lat": 1, "lon": 1, "tags": t} for i, t in enumerate(shops, 1)]
    with sessions() as db:
        db.add(Lead(company="We know them", phone="07400 123402", country="GB"))
        switch_on(db, ["GB"])
        go(db, fake)
        assert sorted(l.company for l in db.scalars(select(Lead).where(Lead.status == "found"))) == ["Branch 1", "By email"]


def test_daily_number_and_the_pile_are_limited(sessions, monkeypatch):
    fake = Map(30)
    with sessions() as db:
        switch_on(db, per_day=8)
        assert [s.added if s else None for s in go(db, fake, 4)] == [3, 3, 2, None]
        assert "tomorrow" in hunt.get(db).note and len(fake.queries) == 3
        monkeypatch.setattr(hunt, "MAX_WAITING", 8)
        assert go(db, fake) == [None] and "wait for you" in hunt.get(db).note


def test_map_servers_are_not_asked_too_often(sessions):
    fake = Map()
    with sessions() as db:
        switch_on(db)
        assert hunt.step(db, fake) and hunt.step(db, fake) is None
        wait = hunt.get(db).next_at - now()
        assert timedelta(minutes=29) < wait <= timedelta(minutes=30)


def test_a_busy_map_server_only_delays_the_same_city(sessions):
    with sessions() as db:
        switch_on(db, ["GB"])
        assert go(db, Map(broken=True)) == [None]
        h = hunt.get(db)
        assert h.cursor == 0 and "London is tried again" in h.note and h.next_at > now()
        assert go(db, Map())[0].city == "London"


def test_deleted_leads_do_not_come_back(sessions, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    monkeypatch.setattr(places, "KEEP_DAYS", 0)
    same = lambda query: Map(3)(query)
    client = TestClient(create_app(sessions, DemoLLM(delay=0), start_worker=False))
    client.post("/api/login", json={"password": "a good password"})
    with sessions() as db:
        switch_on(db, ["GB"])
        go(db, same)
    ids = [l["id"] for l in client.get("/api/leads").json()]
    assert client.post("/api/leads/found", json={"ids": ids[:1], "accept": True}).json() == {"changed": 1}
    assert client.post("/api/leads/found", json={"ids": ids, "accept": False}).json() == {"changed": 2}
    assert [l["status"] for l in client.get("/api/leads").json()] == ["new"]
    with sessions() as db:
        assert go(db, same)[0].added == 0


def test_agent_scores_what_was_found_once_a_day(sessions):
    with sessions() as db:
        switch_on(db, ["GB"], per_day=100)
        go(db, Map(12))
        run = hunt.judge(db)
        assert hunt.judge(db) is None
        tasks = db.scalars(select(Task).where(Task.run_id == run.id)).all()
        assert [t.agent for t in tasks] == ["lead_generator", "lead_generator"] and run.routine
        leads = db.scalars(select(Lead).order_by(Lead.id)).all()
        assert ", ".join(str(l.id) for l in leads[:10]) in tasks[0].brief
    marks = lambda some: [Action(type="score_lead", lead_id=l.id, score=70, reason="Shows no website on the map") for l in some]
    engine = Engine(sessions, FakeLLM(work(actions=marks(leads[:10])), GOOD, work(actions=marks(leads[10:])), GOOD, REPORT))
    while engine.step(run.id):
        pass
    db, run, _ = load(sessions, run.id)
    assert run.status == "done", run.error
    assert {(l.score, l.status) for l in db.scalars(select(Lead))} == {(70, "found")}, "a score does not accept a lead"


def test_nothing_is_scored_without_services_or_while_the_team_is_busy(sessions):
    with sessions() as db:
        switch_on(db)
        go(db, Map())
        db.add(Run(goal="Something else", status="running"))
        db.commit()
        assert hunt.judge(db) is None
        db.scalar(select(Run)).status = "done"
        get_company(db).services = ""
        db.commit()
        assert hunt.judge(db) is None


def test_loaded_map_file_is_used_only_where_it_reaches(sessions):
    from app.db import MapFile
    fake = Map(1)
    with sessions() as db:
        db.add(MapFile(id=1, name="bangladesh", places=1))
        db.add(Place(id="node/99", kind="dentist", name="Rupsha Dental", phone="01900000000", lat=22.82, lon=89.56, from_file=True))
        db.commit()
        assert [p.name for p in places.search(db, "dentist", "Khulna", fake)] == ["Rupsha Dental"] and fake.queries == []
        assert [p.name for p in places.search(db, "dentist", "Leeds, United Kingdom", fake)] == ["Shop 1"] and len(fake.queries) == 1


def test_owner_sets_the_search(tmp_path, sessions, monkeypatch, caplog):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    client = TestClient(create_app(sessions, DemoLLM(delay=0), start_worker=False))
    assert client.get("/api/hunt").status_code == 401
    client.post("/api/login", json={"password": "a good password"})
    s = client.get("/api/hunt").json()
    assert s["active"] is False and len(s["all_countries"]) > 200
    good = {"active": True, "countries": ["GB", "BD"], "kinds": ["dentist"], "per_day": 10}
    assert client.put("/api/hunt", json=good).json()["next"].startswith("dentist in ")
    for wrong in ({"countries": ["XX"]}, {"kinds": ["spaceport"]}, {"kinds": []}, {"per_day": 500}):
        assert client.put("/api/hunt", json={**good, **wrong}).status_code == 422
    assert client.put("/api/map-server", json={"url": "http://plain.example/x"}).status_code == 422
    client.put("/api/map-server", json={"url": "https://127.0.0.1:9/MY-SECRET-KEY/interpreter"})
    monkeypatch.setattr(config, "MAP_SERVERS", [])
    monkeypatch.setattr(places.time, "sleep", lambda s: None)
    r = client.post("/api/map/search", json={"kind": "gym", "place": "Oslo"})
    assert r.status_code == 503
    assert "MY-SECRET-KEY" not in r.text + client.get("/api/hunt").text + caplog.text and client.get("/api/hunt").json()["own_server"]
    client.delete("/api/map-server")
    assert client.get("/api/hunt").json()["own_server"] is False


@pytest.fixture
def owner(sessions, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    client = TestClient(create_app(sessions, DemoLLM(delay=0), start_worker=False))
    client.post("/api/login", json={"password": "a good password"})
    return client


def test_map_shows_leads_searched_cities_and_the_next_one(owner, sessions):
    with sessions() as db:
        switch_on(db, ["GB"])
        go(db, Map(2), 2)
        db.add(Lead(company="Typed in by hand"))
        db.commit()
    m = owner.get("/api/leads/map").json()
    assert len(m["leads"]) == 4 and {l["status"] for l in m["leads"]} == {"found"} and m["leads"][0]["lat"] == 1
    assert {s["name"]: s["added"] for s in m["searched"]} == {"London": 2, "Birmingham": 2}
    assert m["next"]["lat"] and m["countries"]["GB"] == "United Kingdom"
    hunt_off = owner.put("/api/hunt", json={"active": False, "countries": [], "kinds": ["gym"], "per_day": 10})
    assert hunt_off.status_code == 200 and owner.get("/api/leads/map").json()["next"] is None


def test_owner_searches_the_part_of_the_map_on_the_screen(owner, sessions, monkeypatch):
    fake = Map(3)
    monkeypatch.setattr(places, "ask", lambda query, own="": fake(query))
    spot = owner.get("/api/map/city", params={"name": "Leeds"}).json()
    assert (spot["name"], spot["country"]) == ("Leeds", "GB") and owner.get("/api/map/city", params={"name": "Nowhereville"}).status_code == 404
    area = {"kind": "bakery", "lat": 53.81, "lon": -1.55, "radius": 900}
    shops = owner.post("/api/map/around", json=area).json()
    assert "around:900,53.81,-1.55" in fake.queries[0] and {s["country"] for s in shops} == {"GB"}
    assert owner.post("/api/map/add", json={"place_ids": [shops[0]["id"]]}).json() == {"added": 1}
    assert [s["is_lead"] for s in owner.post("/api/map/around", json=area).json()].count(True) == 1 and len(fake.queries) == 1
    for wrong in ({"kind": "spaceport"}, {"radius": 90000}, {"lat": 95}):
        assert owner.post("/api/map/around", json={**area, **wrong}).status_code == 422


def test_only_the_street_server_may_send_pictures(owner):
    r = owner.get("/")
    assert "img-src 'self' data: blob: https://tile.openstreetmap.org;" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    shapes = owner.get("/static/map/countries.json").json()["features"]
    assert {f["properties"]["code"] for f in shapes} >= {"BD", "GB", "US", "SG", "FJ", "RU"} and len(shapes) > 230
