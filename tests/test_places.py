import httpx
import pytest
from sqlalchemy import create_engine, select, text

from app.db import Company, Lead, make_session_factory
from app.leads import map_data, places
from app.leads.towns import OTHER_NAMES, TOWNS
from app.team.agents import AGENTS
from app.team.engine import Action
from tests.test_engine import GOOD, REPORT, load, plan, start, use, work

SHOPS = [
    {"type": "node", "id": 10, "lat": 22.81, "lon": 89.51, "tags": {"name": "Has Site Dental", "website": "https://example.com", "phone": "041-000000"}},
    {"type": "way", "id": 11, "center": {"lat": 22.82, "lon": 89.52}, "tags": {"name": "হাসি ডেন্টাল", "name:en": "Hasi Dental", "phone": "+880 1700-000000; 041-1"}},
    {"type": "node", "id": 12, "lat": 22.83, "lon": 89.53, "tags": {"name": "Quiet Dental"}},
]


class Map:
    def __init__(self):
        self.queries = []

    def __call__(self, query):
        self.queries.append(query)
        return SHOPS


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/test.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT"))
        db.commit()
    return factory


@pytest.fixture
def fake_map(monkeypatch):
    fake = Map()
    real = places.search
    monkeypatch.setattr(places, "search", lambda db, kind, place: real(db, kind, place, fake))
    return fake


def test_search_reads_the_map_once_and_puts_reachable_shops_without_a_website_first(sessions):
    fake = Map()
    with sessions() as db:
        found = places.search(db, "Dentist", "khulna", fake)
        assert [p.name for p in found] == ["Hasi Dental", "Quiet Dental", "Has Site Dental"]
        assert (found[0].id, found[0].phone, found[0].lat) == ("way/11", "+880 1700-000000", 22.82)
        assert "around:8000,22.8158,89.5686" in fake.queries[0]
        places.search(db, "dentist", " Khulna ", fake)
        places.search(db, "dentist", "খুলনা", fake)
        assert len(fake.queries) == 1


def test_unknown_kind_and_unknown_town_are_explained(sessions):
    with sessions() as db:
        with pytest.raises(places.PlacesError, match="Unknown kind"):
            places.search(db, "spaceport", "Khulna", Map())
        with pytest.raises(places.PlacesError, match="city with its country"):
            places.search(db, "dentist", "Nowhereville", Map())


def test_all_64_districts_are_known():
    assert len(TOWNS) == 64
    assert all(20.5 < lat < 26.7 and 88 < lon < 92.7 for lat, lon in TOWNS.values())
    assert set(OTHER_NAMES.values()) <= set(TOWNS)


def test_busy_servers_are_explained(monkeypatch):
    def busy(*args, **kwargs):
        return httpx.Response(200, text="The server is currently overloaded.", request=httpx.Request("POST", "https://x"))
    monkeypatch.setattr(places.httpx, "post", busy)
    monkeypatch.setattr(places.time, "sleep", lambda s: None)
    with pytest.raises(places.PlacesError, match="busy"):
        places.ask("query")


MAP_FILE = """<osm version="0.6">
<node id="1" lat="22.8067" lon="89.4260"><tag k="place" v="town"/><tag k="name" v="ডুমুরিয়া"/><tag k="name:en" v="Dumuria"/></node>
<node id="2" lat="22.8070" lon="89.4265"><tag k="shop" v="clothes"/><tag k="name" v="Rina Fashion"/><tag k="phone" v="01700000000"/></node>
<node id="3" lat="22.8071" lon="89.4266"/><node id="4" lat="22.8072" lon="89.4267"/>
<node id="5" lat="23.8103" lon="90.4125"><tag k="shop" v="clothes"/><tag k="name" v="Dhaka Fashion"/></node>
<node id="6" lat="22.8070" lon="89.4261"><tag k="shop" v="clothes"/></node>
<way id="7"><nd ref="3"/><nd ref="4"/><nd ref="3"/><tag k="shop" v="boutique"/><tag k="name" v="Mita Boutique"/><tag k="website" v="https://example.com"/></way>
</osm>"""


def test_map_file_makes_search_work_without_any_server(sessions, tmp_path):
    path = tmp_path / "small.osm"
    path.write_text(MAP_FILE, encoding="utf-8")
    for _ in range(2):
        map_data.save(sessions, str(path), *map_data.load(str(path)))
    fake = Map()
    with sessions() as db:
        assert [p.name for p in places.search(db, "clothes shop", "Dumuria", fake)] == ["Rina Fashion", "Mita Boutique"]
        assert [p.name for p in places.search(db, "clothes shop", "ডুমুরিয়া", fake)] == ["Rina Fashion", "Mita Boutique"]
        assert [p.id for p in places.search(db, "clothes shop", "Dhaka", fake)] == ["node/5"]
        assert places.search(db, "dentist", "Dhaka", fake) == []
    assert fake.queries == []


@pytest.mark.parametrize("phone, expected", [
    ("+880 1700-000000", "8801700000000"), ("01700000000", "8801700000000"), ("008801700000000", "8801700000000"),
    ("০১৭০০০০০০০০", "8801700000000"), ("041-000000", ""), ("", ""), ("01200000000", ""), ("+44 7400 123456", "447400123456"), ("+49 30 23125000", ""), ("8801700000000", "8801700000000"),
])
def test_whatsapp_number(phone, expected):
    assert places.whatsapp_number(phone) == expected


def add(place_id, **changes):
    return Action(**{**dict(type="add_lead", place_id=place_id, score=80, reason="Dentist without a website on the map"), **changes})


def test_agent_finds_leads_and_the_owner_accepts_them(sessions, fake_map):
    _, llm, run_id = start(sessions, plan(("lead_generator", [])), use("find_businesses", kind="dentist", place="Khulna"),
                           work(actions=[add("way/11")]), GOOD, REPORT)
    assert load(sessions, run_id)[1].status == "done"
    assert "Hasi Dental" in llm.asked[2][2]
    assert "Hasi Dental" in llm.asked[3][2]
    with sessions() as db:
        lead = db.scalar(select(Lead))
        assert (lead.company, lead.phone, lead.status, lead.score) == ("Hasi Dental", "+880 1700-000000", "found", 80)

    message = Action(type="write_message", lead_id=lead.id, body="Hello, do patients ask to book a visit online?")
    _, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[message]))
    assert "the owner has not accepted" in load(sessions, run_id)[1].error
    with sessions() as db:
        db.scalar(select(Lead)).status = "good"
        db.commit()
    _, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[message]), GOOD, REPORT)
    assert load(sessions, run_id)[1].status == "done"


def test_agent_cannot_add_a_business_the_map_never_returned(sessions, fake_map):
    _, _, run_id = start(sessions, plan(("lead_generator", [])), work(actions=[add("node/999")]))
    assert "never returned" in load(sessions, run_id)[1].error


def test_the_same_business_is_added_once(sessions, fake_map):
    for _ in range(2):
        _, _, run_id = start(sessions, plan(("lead_generator", [])), use("find_businesses", kind="dentist", place="Khulna"),
                             work(actions=[add("way/11")]), GOOD, REPORT)
    assert "already a lead" in load(sessions, run_id)[1].error
    with sessions() as db:
        assert len(db.scalars(select(Lead)).all()) == 1


def test_only_sales_people_who_need_the_map_have_it():
    assert {a.key for a in AGENTS.values() if a.uses_map} == {"lead_generator", "territory_manager"}


def test_database_of_an_older_version_is_upgraded(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("CREATE TABLE leads (id INTEGER PRIMARY KEY, company VARCHAR(160), person VARCHAR(120), email VARCHAR(200), notes TEXT, "
                       "source VARCHAR(20), status VARCHAR(20), score INTEGER, reason TEXT, do_not_contact BOOLEAN, emailed_at DATETIME, created_at DATETIME)"))
        c.execute(text("INSERT INTO leads (id, company, status) VALUES (1, 'Old shop', 'new')"))
    engine.dispose()
    for _ in range(2):
        sessions = make_session_factory(url)
    with sessions() as db:
        lead = db.get(Lead, 1)
        assert (lead.company, lead.phone, lead.place_id) == ("Old shop", "", "")
