"""Searches the map for new leads by itself, city after city, anywhere in the world. It needs no AI model."""

import logging
import threading
from datetime import timedelta

from sqlalchemy import func, select

from app import config
from app.db import Hunt, HuntStep, Lead, Place, Run, Task, get_company, now
from app.leads import places, world
from app.team.routines import BUSY

log = logging.getLogger("kormi.hunt")
FIRST_KINDS = ["dentist", "clinic", "restaurant", "beauty salon", "gym", "furniture shop", "travel agency", "real estate"]
AGAIN_DAYS = 60
MAX_WAITING = 200
PER_TASK = 10


def get(db):
    hunt = db.get(Hunt, 1)
    if hunt is None:
        hunt = Hunt(id=1, countries=[], kinds=list(FIRST_KINDS))
        db.add(hunt)
        db.commit()
    return hunt


def change(db, active, countries, kinds, per_day):
    hunt = get(db)
    if (hunt.countries, hunt.kinds) != (countries, kinds):
        hunt.cursor, hunt.started_at = 0, now()
    if active and not hunt.active:
        hunt.next_at = None
    hunt.active, hunt.countries, hunt.kinds, hunt.per_day, hunt.note = active, countries, kinds, per_day, ""
    db.commit()
    return hunt


def where_next(hunt):
    """The city and kind for this step, or None when everything was searched. Each city gets one kind per round."""
    cities = world.tour(tuple(hunt.countries))
    if not cities or hunt.cursor >= len(cities) * len(hunt.kinds):
        return None
    turn, i = divmod(hunt.cursor, len(cities))
    return cities[i], hunt.kinds[(i + turn) % len(hunt.kinds)]


def waiting(db):
    return db.scalar(select(func.count()).select_from(Lead).where(Lead.status == "found")) or 0


def added_today(db):
    return db.scalar(select(func.sum(HuntStep.added)).where(HuntStep.created_at > now() - timedelta(days=1))) or 0


def fresh(db, found):
    """Only businesses we can reach, that show no website, and that we do not know yet."""
    known = {"place": set(), "phone": set(), "email": set()}
    for place_id, phone, email, country in db.execute(select(Lead.place_id, Lead.phone, Lead.email, Lead.country)):
        known["place"].add(place_id)
        known["phone"].add(places.same_phone(phone, country))
        known["email"].add(email.lower())
    chosen = []
    for p in found:
        phone, email = places.same_phone(p.phone, p.country), p.email.lower()
        if p.website or p.dismissed or not (phone or email) or p.id in known["place"] or (phone and phone in known["phone"]) or (email and email in known["email"]):
            continue
        # Two branches with one number are one lead.
        known["phone"].add(phone)
        known["email"].add(email)
        chosen.append(p)
    return chosen


def step(db, send=None):
    """Search one city for one kind of business. Returns the step, or None when there was nothing to do."""
    from app.team.engine import lead_from_place

    hunt = get(db)
    if not hunt.active or (hunt.next_at and hunt.next_at > now()):
        return None
    hunt.next_at = now() + timedelta(seconds=86400 / max(1, config.MAP_SEARCHES_PER_DAY))
    hunt.note = ""
    room = hunt.per_day - added_today(db)
    if waiting(db) >= MAX_WAITING:
        hunt.note = f"{MAX_WAITING} leads wait for you. Accept or delete some, and the search goes on."
    elif room <= 0:
        hunt.note = "Today's leads are found. The search goes on tomorrow."
    if hunt.note:
        db.commit()
        return None
    target = where_next(hunt)
    if target is None:
        if hunt.started_at > now() - timedelta(days=AGAIN_DAYS):
            hunt.note = "Every place you chose is searched. Choose more countries or kinds, or wait until it starts over."
            db.commit()
            return None
        hunt.cursor, hunt.started_at = 0, now()
        target = where_next(hunt)
        if target is None:
            db.commit()
            return None
    city, kind = target
    db.commit()
    try:
        found = places.search_around(db, kind, city, send, reachable=True)
    except places.PlacesError:
        db.rollback()
        hunt.next_at = now() + timedelta(minutes=10)
        hunt.note = f"The map servers are busy. {city.name} is tried again in 10 minutes."
        db.commit()
        return None
    # A few from each city, so one day does not go to one town.
    chosen = fresh(db, found)[:min(room, max(3, hunt.per_day // 4))]
    db.add_all([lead_from_place(p, "found", city=f"{city.name}, {world.countries()[city.country]}") for p in chosen])
    done = HuntStep(city=city.name, country=city.country, kind=kind, found=len(found), added=len(chosen))
    db.add(done)
    hunt.cursor += 1
    db.commit()
    return done


def judge(db):
    """Once a day, let the lead generation agent score what was found. The plan is ready, so no planning call is needed."""
    hunt = get(db)
    if not hunt.active or (hunt.judged_at and hunt.judged_at > now() - timedelta(hours=20)):
        return None
    if not get_company(db).services or db.scalar(select(Run.id).where(Run.status.in_(BUSY)).limit(1)):
        return None
    ids = db.scalars(select(Lead.id).where(Lead.status == "found", Lead.score.is_(None)).order_by(Lead.id).limit(2 * PER_TASK)).all()
    if not ids:
        return None
    run = Run(goal=f"Score the {len(ids)} newest leads from the automatic search", status="running", routine="Automatic search",
              plan="The lead generation agent reads each new lead and scores it, and the sales manager checks the scores.")
    db.add(run)
    db.flush()
    for number, start in enumerate(range(0, len(ids), PER_TASK), 1):
        group = ", ".join(str(i) for i in ids[start:start + PER_TASK])
        db.add(Task(
            run_id=run.id, number=number, title=f"Score new leads, group {number}", agent="lead_generator", reviewer="sales_manager", depends_on=[],
            brief=f"Read each of these leads and give it a score: {group}. Judge how well it fits our services and target customers, and whether we can serve its country. "
                  "Add no new leads. List them in a table with the best first.",
        ))
    hunt.judged_at = now()
    db.commit()
    return run


class Hunter(threading.Thread):
    """Runs next to the worker, because a slow map server must not hold up the agents."""

    def __init__(self, sessions, llm):
        super().__init__(daemon=True, name="kormi-hunter")
        self.sessions, self.llm = sessions, llm
        self.quit, self.wake = threading.Event(), threading.Event()

    def run(self):
        while not self.quit.is_set():
            try:
                with self.sessions() as db:
                    step(db)
                    if not self.llm.demo:
                        judge(db)
            except Exception:
                log.exception("Search step failed")
            self.wake.wait(30)
            self.wake.clear()

    def stop(self):
        self.quit.set()
        self.wake.set()


def on_the_map(db):
    """Where the leads and the searched cities are."""
    leads = db.execute(select(Lead, Place.lat, Place.lon).join(Place, Place.id == Lead.place_id).order_by(Lead.id.desc()).limit(3000)).all()
    searched = {}
    for name, code, added in db.execute(select(HuntStep.city, HuntStep.country, HuntStep.added).order_by(HuntStep.id.desc()).limit(3000)):
        city = world.find(name, code)
        if city:
            spot = searched.setdefault((name, code), {"name": name, "country": code, "lat": city.lat, "lon": city.lon, "added": 0})
            spot["added"] += added
    hunt = get(db)
    target = where_next(hunt) if hunt.active else None
    return {
        "leads": [{"id": l.id, "name": l.company or l.person, "phone": l.phone, "email": l.email, "status": l.status, "score": l.score, "country": l.country,
                   "notes": l.notes, "blocked": l.do_not_contact, "place": l.place_id, "lat": lat, "lon": lon} for l, lat, lon in leads],
        "searched": list(searched.values()),
        "next": {"kind": target[1], "name": target[0].name, "lat": target[0].lat, "lon": target[0].lon} if target else None,
        "countries": world.countries(), "kinds": list(places.KINDS), "tiles": config.MAP_TILES,
    }


def state(db):
    hunt = get(db)
    steps = db.scalars(select(HuntStep).order_by(HuntStep.id.desc()).limit(6)).all()
    target = where_next(hunt)
    return {
        "active": hunt.active, "countries": hunt.countries, "kinds": hunt.kinds, "per_day": hunt.per_day, "note": hunt.note, "next_at": hunt.next_at,
        "next": f"{target[1]} in {target[0].name}, {world.countries()[target[0].country]}" if target else "",
        "today": added_today(db), "waiting": waiting(db), "searches": db.scalar(select(func.count()).select_from(HuntStep)),
        "steps": [{"city": s.city, "country": world.countries().get(s.country, s.country), "kind": s.kind, "found": s.found, "added": s.added} for s in steps],
        "all_countries": world.countries(), "all_kinds": list(places.KINDS), "own_server": bool(places.own_server(db)),
    }
