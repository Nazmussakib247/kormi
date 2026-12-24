import csv
import hmac
import io
import logging
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app import config
from app.ai.demo import DemoLLM
from app.ai.llm import LLM, Brain
from app.api import files_api, office_api
from app.connect import mailer
from app.connect.telegram import Bot
from app.db import Call, Candidate, Email, ExamResult, Job, Lead, Memory, Note, Place, PullRequest, Run, Task, Ticket, ToolUse, get_company, make_session_factory, now
from app.guests import ALLOWED, Guests, Office
from app.leads import hunt, places, world
from app.office import calls
from app.team import routines
from app.team.agents import AGENTS, DEPARTMENTS
from app.team.engine import lead_from_place, owner_decision

logging.basicConfig(level=logging.INFO)
# httpx writes every address it calls to the log, and a Telegram address contains the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
STATIC = Path(__file__).parent / "static"
OPEN_RUNS = (*routines.BUSY, "waiting_owner")


class RateLimit:
    """Counts all visitors together. The address a proxy reports can be faked, so it is not used."""

    def __init__(self, times, seconds):
        self.times, self.seconds = times, seconds
        self.hits = deque()

    def __call__(self):
        hits, moment = self.hits, time.monotonic()
        while hits and moment - hits[0] > self.seconds:
            hits.popleft()
        if len(hits) >= self.times:
            raise HTTPException(429, "Too many attempts. Wait a few minutes and try again.")
        hits.append(moment)


class LoginIn(BaseModel):
    password: str = Field(max_length=200)


class CompanyIn(BaseModel):
    name: str = Field(max_length=120)
    services: str = Field(default="", max_length=2000)
    customers: str = Field(default="", max_length=2000)
    facts: str = Field(default="", max_length=6000)
    language: Literal["English", "Bangla"] = "English"
    auto_send: bool = False


class LeadIn(BaseModel):
    company: str = Field(default="", max_length=160)
    person: str = Field(default="", max_length=120)
    email: EmailStr | Literal[""] = ""
    phone: str = Field(default="", max_length=60)
    notes: str = Field(default="", max_length=2000)


class LeadChange(BaseModel):
    do_not_contact: bool | None = None
    accepted: Literal[True] | None = None
    contacted: Literal[True] | None = None


class MapSearchIn(BaseModel):
    kind: str = Field(max_length=40)
    place: str = Field(min_length=2, max_length=80)


class AroundIn(BaseModel):
    kind: str = Field(max_length=40)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)
    radius: int = Field(ge=200, le=10000)


class MapAddIn(BaseModel):
    place_ids: list[str] = Field(min_length=1, max_length=60)


class FoundIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    accept: bool


class ImportIn(BaseModel):
    text: str = Field(max_length=200_000)


class ContactIn(BaseModel):
    person: str = Field(min_length=1, max_length=120)
    company: str = Field(default="", max_length=160)
    email: EmailStr
    message: str = Field(min_length=5, max_length=5000)
    topic: Literal["new", "help"] = "new"
    website: str = ""  # hidden field, only bots fill it in


class RunIn(BaseModel):
    goal: str = Field(min_length=10, max_length=2000)


class DecisionIn(BaseModel):
    decision: Literal["approve", "revise", "reject"]
    feedback: str = Field(default="", max_length=2000)


def create_app(sessions=None, llm=None, start_worker=True):
    if not config.OWNER_PASSWORD:
        raise RuntimeError("Set OWNER_PASSWORD in .env before starting. See .env.example.")
    sessions = sessions or make_session_factory()
    if llm is None:
        llm = Brain(LLM(sessions=sessions), DemoLLM())
    own = Office(sessions, llm)
    bot = Bot(sessions, own.engine, own.worker.wake.set)
    hunter = hunt.Hunter(sessions, llm)
    guests = Guests(start_workers=start_worker, delay=getattr(llm, "guest_delay", 2.0))

    @asynccontextmanager
    async def lifespan(app):
        if start_worker:
            own.worker.start()
            bot.start()
            hunter.start()
        yield
        own.worker.stop()
        bot.stop()
        hunter.stop()
        guests.close_all()

    app = FastAPI(title=config.APP_NAME, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=2000)
    app.add_middleware(
        SessionMiddleware, secret_key=config.SECRET_KEY, same_site="strict",
        https_only=config.COOKIE_SECURE, max_age=7 * 24 * 3600,
    )

    def office(request: Request):
        """The owner's company for the owner, and a visitor's own sample company for a visitor."""
        if request.session.get("owner"):
            return own
        found = guests.find(request.session.get("guest", ""))
        if found is None:
            raise HTTPException(401, "Sign in first.")
        if not ALLOWED.match(request.url.path):
            raise HTTPException(403, "This part is closed in the demo.")
        return found

    def database(place=Depends(office)):
        with place.sessions() as db:
            yield db

    def called_company(request: Request):
        """A visitor of the demo calls their own sample company, everyone else the real one."""
        return guests.find(request.session.get("guest", "")) or own

    def own_database():
        """For the public pages, which always belong to the real company."""
        with sessions() as db:
            yield db

    signed_in = [Depends(office)]

    @app.post("/api/demo", dependencies=[Depends(RateLimit(40, 3600))])
    def visit(request: Request):
        if not config.DEMO_FOR_VISITORS:
            raise HTTPException(404, "Not found.")
        if not guests.find(request.session.get("guest", "")):
            request.session.clear()
            request.session["guest"] = guests.open()
        return {"ok": True}

    def known(request):
        return bool(request.session.get("owner") or guests.find(request.session.get("guest", "")))

    @app.post("/api/login", dependencies=[Depends(RateLimit(15, 600))])
    def login(data: LoginIn, request: Request):
        if not hmac.compare_digest(data.password.encode(), config.OWNER_PASSWORD.encode()):
            raise HTTPException(401, "That password is not right.")
        request.session.clear()
        request.session["owner"] = True
        return {"ok": True}

    @app.post("/api/logout")
    def logout(request: Request):
        if request.session.get("guest") in guests.offices:
            guests.close(request.session["guest"])
        request.session.clear()
        return {"ok": True}

    @app.get("/api/overview", dependencies=signed_in)
    def overview(db=Depends(database), place=Depends(office)):
        company = get_company(db)
        runs = db.scalars(select(Run).order_by(Run.id.desc()).limit(30)).all()
        waiting = db.execute(
            select(Task.run_id, func.count()).where(Task.status == "waiting_owner").group_by(Task.run_id)
        ).all()
        return {
            "app": config.APP_NAME,
            "demo": place.llm.demo,
            "guest": place.guest,
            "email_ready": mailer.ready() and not place.guest,
            "open_tickets": db.scalar(select(func.count()).select_from(Ticket).where(Ticket.status.in_(("open", "ready")))),
            "company": row(company),
            "agents": [{"key": a.key, "name": a.name, "job": a.job, "reviewer": a.reviewer} for a in AGENTS.values()],
            "departments": [{"key": d.key, "name": d.name, "agents": [a.key for a in d.agents], "people": d.people} for d in DEPARTMENTS],
            "exams": {
                e.agent: {"passed": e.passed, "score": e.score, "problems": e.problems, "feedback": e.feedback, "created_at": e.created_at}
                for e in db.scalars(select(ExamResult))
            },
            "runs": [
                {"id": r.id, "goal": r.goal, "status": r.status, "routine": r.routine, "waiting": dict(map(tuple, waiting)).get(r.id, 0)}
                for r in runs
            ],
        }

    @app.put("/api/company", dependencies=signed_in)
    def save_company(data: CompanyIn, db=Depends(database)):
        company = get_company(db)
        for key, value in data.model_dump().items():
            setattr(company, key, value.strip() if isinstance(value, str) else value)
        db.commit()
        return row(company)

    @app.get("/api/leads", dependencies=signed_in)
    def list_leads(db=Depends(database)):
        return [row(l) for l in db.scalars(select(Lead).order_by(Lead.score.desc().nulls_last(), Lead.id.desc()).limit(500))]

    @app.post("/api/leads", dependencies=signed_in, status_code=201)
    def add_lead(data: LeadIn, db=Depends(database)):
        if not (data.company or data.person):
            raise HTTPException(422, "Give a company or a person's name.")
        if data.email and find_lead(db, data.email):
            raise HTTPException(409, "A lead with this email is already in the list.")
        lead = Lead(**data.model_dump())
        db.add(lead)
        db.commit()
        return row(lead)

    @app.post("/api/leads/import", dependencies=signed_in)
    def import_leads(data: ImportIn, db=Depends(database)):
        reader = csv.DictReader(io.StringIO(data.text.strip()))
        columns = [(c or "").strip().lower() for c in reader.fieldnames or []]
        if not {"company", "person"} & set(columns):
            raise HTTPException(422, "The first line must name the columns: company, person, email, phone, notes.")
        reader.fieldnames = columns
        added, skipped = 0, []
        for line, item in enumerate(reader, 2):
            if line > 1001:
                skipped.append("Only the first 1000 rows were read.")
                break
            values = {k: (item.get(k) or "").strip() for k in ("company", "person", "email", "phone", "notes")}
            try:
                lead = LeadIn(**values)
            except ValueError:
                skipped.append(f"Line {line}: a value is too long or the email is not valid.")
                continue
            if not (lead.company or lead.person):
                skipped.append(f"Line {line}: no company or person.")
            elif lead.email and find_lead(db, lead.email):
                skipped.append(f"Line {line}: {lead.email} is already in the list.")
            else:
                db.add(Lead(**lead.model_dump()))
                db.flush()
                added += 1
        db.commit()
        return {"added": added, "skipped": skipped}

    @app.patch("/api/leads/{lead_id}", dependencies=signed_in)
    def change_lead(lead_id: int, data: LeadChange, db=Depends(database)):
        lead = get_or_404(db, Lead, lead_id)
        if data.do_not_contact is not None:
            lead.do_not_contact = data.do_not_contact
        if data.accepted and lead.status == "found":
            lead.status = "new" if lead.score is None else "good" if lead.score >= 60 else "weak"
        if data.contacted:
            lead.status, lead.emailed_at = "contacted", now()
        db.commit()
        return row(lead)

    @app.delete("/api/leads/{lead_id}", dependencies=signed_in, status_code=204)
    def delete_lead(lead_id: int, db=Depends(database)):
        forget_lead(db, get_or_404(db, Lead, lead_id))
        db.commit()

    def forget_lead(db, lead):
        # Remembered on the map, so the automatic search does not bring it back.
        place = db.get(Place, lead.place_id) if lead.place_id else None
        if place:
            place.dismissed = True
        db.delete(lead)

    @app.post("/api/leads/found", dependencies=signed_in)
    def decide_found(data: FoundIn, db=Depends(database)):
        """Accept or delete many found leads at once."""
        leads = db.scalars(select(Lead).where(Lead.status == "found", Lead.id.in_(data.ids))).all()
        for lead in leads:
            if data.accept:
                lead.status = "new" if lead.score is None else "good" if lead.score >= 60 else "weak"
            else:
                forget_lead(db, lead)
        db.commit()
        return {"changed": len(leads)}

    @app.get("/api/memories", dependencies=signed_in)
    def list_memories(db=Depends(database), place=Depends(office)):
        found = select(Memory).where(Memory.active, Memory.demo == place.llm.demo).order_by(Memory.id.desc()).limit(200)
        return [row(m) for m in db.scalars(found)]

    @app.delete("/api/memories/{memory_id}", dependencies=signed_in, status_code=204)
    def forget(memory_id: int, db=Depends(database)):
        db.delete(get_or_404(db, Memory, memory_id))
        db.commit()

    @app.get("/api/map", dependencies=signed_in)
    def map_kinds():
        return {"kinds": list(places.KINDS)}

    @app.post("/api/map/search", dependencies=signed_in)
    def search_map(data: MapSearchIn, db=Depends(database)):
        try:
            found = places.search(db, data.kind, data.place)
        except places.PlacesError as e:
            raise HTTPException(503 if "busy" in str(e) else 422, str(e))
        known = set(db.scalars(select(Lead.place_id).where(Lead.place_id != "")))
        return [{**row(p), "is_lead": p.id in known} for p in found]

    @app.get("/api/leads/map", dependencies=signed_in)
    def lead_map(db=Depends(database)):
        return hunt.on_the_map(db)

    @app.get("/api/map/city", dependencies=signed_in)
    def go_to_city(name: str = Query(min_length=2, max_length=80), db=Depends(database)):
        try:
            return places.find_city(db, name)._asdict()
        except places.PlacesError as e:
            raise HTTPException(404, str(e))

    @app.post("/api/map/around", dependencies=signed_in)
    def search_around(data: AroundIn, db=Depends(database)):
        """The part of the map the owner is looking at."""
        if data.kind not in places.KINDS:
            raise HTTPException(422, "Choose a kind of business from the list.")
        near = world.nearest(data.lat, data.lon)
        spot = near._replace(lat=round(data.lat, 3), lon=round(data.lon, 3))
        try:
            found = places.search_around(db, data.kind, spot, radius=data.radius)
        except places.PlacesError as e:
            raise HTTPException(503, str(e))
        known = set(db.scalars(select(Lead.place_id).where(Lead.place_id != "")))
        return [{**row(p), "is_lead": p.id in known} for p in found]

    @app.post("/api/map/add", dependencies=signed_in)
    def add_from_map(data: MapAddIn, db=Depends(database)):
        known = set(db.scalars(select(Lead.place_id).where(Lead.place_id != "")))
        chosen = db.scalars(select(Place).where(Place.id.in_(set(data.place_ids) - known))).all()
        db.add_all([lead_from_place(p, "new") for p in chosen])
        db.commit()
        return {"added": len(chosen)}

    # The public form on /contact. This is how strangers become leads.
    @app.post("/api/contact", dependencies=[Depends(RateLimit(60, 600))])
    def contact(data: ContactIn, db=Depends(own_database)):
        if data.website:
            return {"ok": True}
        if data.topic == "help":
            db.add(Ticket(person=data.person, company=data.company, email=data.email, message=data.message))
            db.commit()
            return {"ok": True}
        lead = find_lead(db, data.email)
        if lead:
            lead.notes = f"{data.message}\n\n{lead.notes}"[:4000]
        else:
            db.add(Lead(company=data.company, person=data.person, email=data.email, notes=data.message, source="contact form"))
        db.commit()
        return {"ok": True}

    @app.get("/api/public")
    def public(request: Request, place=Depends(called_company), db=Depends(own_database)):
        company = get_company(db)
        if place.guest:
            with place.sessions() as sample:
                company = get_company(sample)
        return {"name": company.name or config.APP_NAME, "services": company.services, "demo": config.DEMO_FOR_VISITORS, "calls": place.guest or calls.turned_on(db) or bool(request.session.get("owner"))}

    def open_line(request: Request, place=Depends(called_company)):
        with place.sessions() as db:
            if not (place.guest or request.session.get("owner") or calls.turned_on(db)):
                raise HTTPException(404, "The phone line is closed.")
            yield db

    def current_call(key: str, db):
        call = db.scalar(select(Call).where(Call.key == key, Call.source == "web"))
        if call is None:
            raise HTTPException(404, "Not found.")
        return call

    @app.post("/api/call", dependencies=[Depends(RateLimit(30, 600))])
    def start_call(data: calls.StartIn, db=Depends(open_line)):
        if not calls.room_today(db):
            raise HTTPException(429, "The line is full for today. Please use the contact form.")
        call = calls.start(db, data.language)
        return {"key": call.key, "reply": call.lines[0]["text"]}

    @app.post("/api/call/{key}/say", dependencies=[Depends(RateLimit(200, 600))])
    def say(key: str, data: calls.SayIn, db=Depends(open_line), place=Depends(called_company)):
        call = current_call(key, db)
        if call.status != "open":
            raise HTTPException(409, "This call is over.")
        return calls.say(db, place.llm, call, data.text.strip() or "...")

    @app.post("/api/call/{key}/end")
    def end_call(key: str, db=Depends(open_line)):
        call = current_call(key, db)
        calls.finish(db, call)
        db.commit()
        return {"reply": calls.WORDS[call.language]["bye"]}

    def caller_key(request: Request, db=Depends(own_database)):
        if not calls.right_key(db, request.headers.get("authorization")):
            raise HTTPException(401, "The key is not right.")

    outside = [Depends(RateLimit(120, 600)), Depends(caller_key)]

    @app.post("/api/calls", dependencies=outside, status_code=201)
    def report_call(data: calls.OutsideCall, db=Depends(own_database)):
        try:
            call = calls.from_outside(db, data)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return {"call": call.id, "ticket": call.ticket_id}

    @app.post("/api/calls/look", dependencies=outside)
    def look_for_call(data: calls.LookIn, db=Depends(own_database)):
        return calls.look(db, data.question)

    @app.get("/call")
    def call_page():
        return FileResponse(STATIC / "call.html")

    @app.post("/api/runs", dependencies=signed_in, status_code=201)
    def start_run(data: RunIn, db=Depends(database), place=Depends(office)):
        if db.scalar(select(Run.id).where(Run.status.in_(routines.BUSY)).limit(1)):
            raise HTTPException(409, "The team is still on another goal. Finish or stop it first.")
        company = get_company(db)
        if not (company.name and company.services):
            raise HTTPException(409, "Write your services on the Company page first, so the agents know what you sell.")
        run = Run(goal=data.goal.strip(), demo=place.llm.demo)
        db.add(run)
        db.commit()
        place.worker.wake.set()
        return {"id": run.id}

    @app.get("/api/runs/{run_id}", dependencies=signed_in)
    def show_run(run_id: int, db=Depends(database)):
        run = get_or_404(db, Run, run_id)
        tasks = db.scalars(select(Task).where(Task.run_id == run_id).order_by(Task.number)).all()
        notes = db.scalars(select(Note).where(Note.run_id == run_id).order_by(Note.id)).all()
        uses = db.scalars(select(ToolUse).where(ToolUse.run_id == run_id).order_by(ToolUse.id)).all()
        emails = db.scalars(
            select(Email).join(Task, Task.id == Email.task_id).where(Task.run_id == run_id).order_by(Email.id)
        ).all()
        pulls = db.scalars(select(PullRequest).where(PullRequest.task_id.in_([t.id for t in tasks])).order_by(PullRequest.id)).all()
        wanted = {a["lead_id"] for t in tasks if t.output for a in t.output["actions"] if a["lead_id"] is not None}
        leads = db.scalars(select(Lead).where(Lead.id.in_(wanted))).all() if wanted else []
        return {
            **row(run),
            "active_agent": active_agent(run),
            "tasks": [
                {**row(t), "notes": [row(n) for n in notes if n.task_id == t.id],
                 "tools": [row(u) for u in uses if u.task_id == t.id],
                 "emails": [row(e) for e in emails if e.task_id == t.id],
                 "pulls": [row(p) for p in pulls if p.task_id == t.id]}
                for t in tasks
            ],
            "leads": {
                l.id: {"company": l.company, "person": l.person, "email": l.email, "phone": l.phone, "status": l.status,
                       "whatsapp": places.whatsapp_number(l.phone, l.country), "do_not_contact": l.do_not_contact}
                for l in leads
            },
            "tickets": {t.id: {"person": t.person, "message": t.message[:600]} for t in db.scalars(select(Ticket).where(Ticket.id.in_(
                [a["ticket_id"] for t in tasks if t.output for a in t.output["actions"] if a.get("ticket_id")])))},
            "candidates": {c.id: {"name": c.name, "must": j.must, "nice": j.nice} for c, j in db.execute(
                select(Candidate, Job).join(Job, Job.id == Candidate.job_id).where(Candidate.id.in_(
                    [a["candidate_id"] for t in tasks if t.output for a in t.output["actions"] if a.get("candidate_id")])))},
            "places": {p.id: p.name for p in db.scalars(select(Place).where(Place.id.in_(
                [a["place_id"] for t in tasks if t.output for a in t.output["actions"] if a.get("place_id")])))},
        }

    @app.post("/api/runs/{run_id}/stop", dependencies=signed_in)
    def stop_run(run_id: int, db=Depends(database)):
        run = get_or_404(db, Run, run_id)
        if run.status not in OPEN_RUNS:
            raise HTTPException(409, "This goal is already closed.")
        run.status, run.activity, run.finished_at = "stopped", "", now()
        db.commit()
        return {"ok": True}

    @app.post("/api/runs/{run_id}/resume", dependencies=signed_in)
    def resume_run(run_id: int, db=Depends(database), place=Depends(office)):
        run = get_or_404(db, Run, run_id)
        if run.status != "paused":
            raise HTTPException(409, "Only a paused goal can continue.")
        planned = db.scalar(select(Task.id).where(Task.run_id == run.id).limit(1))
        run.status, run.error, run.calls = "running" if planned else "planning", "", 0
        db.commit()
        place.worker.wake.set()
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/decision", dependencies=signed_in)
    def decide(task_id: int, data: DecisionIn, db=Depends(database), place=Depends(office)):
        task = get_or_404(db, Task, task_id)
        try:
            owner_decision(db, place.engine, task, data.decision, data.feedback.strip())
        except ValueError as e:
            raise HTTPException(409, str(e))
        place.worker.wake.set()
        return {"ok": True}

    app.include_router(office_api.build(database, office, hunter), prefix="/api", dependencies=signed_in)
    app.include_router(files_api.build(database, office), prefix="/api", dependencies=signed_in)

    @app.get("/invoice/{invoice_id}")
    def invoice_page(request: Request, invoice_id: int):
        if not known(request):
            return RedirectResponse("/login")
        return FileResponse(STATIC / "invoice.html")

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/")
    def home(request: Request):
        if not known(request):
            return RedirectResponse("/login")
        return FileResponse(STATIC / "index.html")

    @app.get("/login")
    def login_page():
        return FileResponse(STATIC / "login.html")

    @app.get("/contact")
    def contact_page():
        return FileResponse(STATIC / "contact.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    tiles = f" https://{httpx.URL(config.MAP_TILES).host}" if config.MAP_TILES.startswith("https://") else ""

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", f"default-src 'self'; img-src 'self' data: blob:{tiles}; frame-ancestors 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        # OpenStreetMap wants to know which site shows its map. It gets the address of the site, not of the page.
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    return app


def active_agent(run):
    """The agent at work now. The activity line always starts with its name."""
    names = [a for a in AGENTS.values() if run.activity.startswith(a.name + " ")]
    return max(names, key=lambda a: len(a.name)).key if names else None


def row(item):
    return {c.key: getattr(item, c.key) for c in item.__table__.columns}


def get_or_404(db, model, item_id):
    item = db.get(model, item_id)
    if item is None:
        raise HTTPException(404, "Not found.")
    return item


def find_lead(db, email):
    return db.scalar(select(Lead).where(func.lower(Lead.email) == email.lower()))
