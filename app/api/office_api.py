"""Routes for the records, tickets, posts and AI services. main.py adds them behind the owner's login."""

import time
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy import func, select

from app import config, settings
from app.ai import providers
from app.ai.keys import lock, unlock
from app.ai.llm import parse_json
from app.connect import github, telegram
from app.db import AIProvider, Call, Email, Invoice, MoneyEntry, Post, PullRequest, Routine, Run, Ticket, get_company, now
from app.leads import hunt, places, world
from app.office import books, calls
from app.team import routines
from app.team.engine import Review
from app.team.picture import Picture, draw
from app.team.results import results


class PaymentIn(BaseModel):
    amount: books.Decimal = Field(gt=0, le=10**12, decimal_places=2)
    day: books.date | None = None


class InvoiceChange(BaseModel):
    status: Literal["sent", "cancelled"]


class TicketIn(BaseModel):
    person: str = Field(min_length=1, max_length=120)
    company: str = Field(default="", max_length=160)
    email: EmailStr | Literal[""] = ""
    message: str = Field(min_length=5, max_length=5000)


class TicketChange(BaseModel):
    status: Literal["open", "answered", "closed"]


class PublishIn(BaseModel):
    png: str = Field(default="", max_length=8_000_000)
    by_hand: bool = False


class ProviderIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["openai", "anthropic", "gemini"]
    url: str = Field(pattern=r"^https?://", max_length=300)
    key: str = Field(default="", max_length=600)
    model: str = Field(min_length=1, max_length=120)
    role: Literal["both", "worker", "reviewer"] = "both"
    active: bool = True
    price_in: float = Field(default=0, ge=0, le=10000)
    price_out: float = Field(default=0, ge=0, le=10000)


class ModelsIn(BaseModel):
    kind: Literal["openai", "anthropic", "gemini"]
    url: str = Field(pattern=r"^https?://", max_length=300)
    key: str = Field(default="", max_length=600)
    provider_id: int | None = None


class RepoIn(BaseModel):
    token: str = Field(min_length=10, max_length=300)
    repo: str = Field(min_length=3, max_length=200)


class HuntIn(BaseModel):
    active: bool
    countries: list[str] = Field(max_length=260)
    kinds: list[str] = Field(min_length=1, max_length=40)
    per_day: int = Field(ge=1, le=100)


class ServerIn(BaseModel):
    url: str = Field(pattern=r"^https://\S+$", max_length=400)


class SwitchIn(BaseModel):
    on: bool


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=300)


class RoutineIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    goal: str = Field(min_length=10, max_length=2000)
    when: Literal["daily", "weekly", "monthly", "ticket", "lead"]
    hour: int = Field(default=9, ge=0, le=23)
    weekday: int = Field(default=0, ge=0, le=6)
    day: int = Field(default=1, ge=1, le=28)
    active: bool = True


def build(database, office, hunter):
    api = APIRouter()

    def find(db, model, item_id):
        item = db.get(model, item_id)
        if item is None:
            raise HTTPException(404, "Not found.")
        return item

    def table(name):
        if name not in books.TABLES:
            raise HTTPException(404, "Not found.")
        return books.TABLES[name]

    def read(shape, data):
        try:
            return shape.model_validate(data)
        except ValidationError as e:
            first = e.errors()[0]
            raise HTTPException(422, f"{'.'.join(map(str, first['loc']))}: {first['msg']}")

    @api.get("/books/summary")
    def summary(month: str = Query(default="", pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$"), db=Depends(database)):
        return books.summary(db, month)

    @api.get("/records/{name}")
    def list_records(name: str, db=Depends(database)):
        model, _ = table(name)
        order = (MoneyEntry.day.desc(), MoneyEntry.id.desc()) if model is MoneyEntry else (model.id.desc(),)
        return [books.row(r) for r in db.scalars(select(model).order_by(*order).limit(500))]

    @api.post("/records/{name}", status_code=201)
    def add_record(name: str, data: dict, db=Depends(database)):
        model, shape = table(name)
        item = model(**read(shape, data).model_dump())
        db.add(item)
        db.commit()
        return books.row(item)

    @api.put("/records/{name}/{item_id}")
    def change_record(name: str, item_id: int, data: dict, db=Depends(database)):
        model, shape = table(name)
        item = find(db, model, item_id)
        if getattr(item, "invoice_id", None):
            raise HTTPException(409, "This entry belongs to an invoice.")
        for key, value in read(shape, data).model_dump().items():
            setattr(item, key, value)
        db.commit()
        return books.row(item)

    @api.delete("/records/{name}/{item_id}", status_code=204)
    def delete_record(name: str, item_id: int, db=Depends(database)):
        item = find(db, table(name)[0], item_id)
        if getattr(item, "invoice_id", None):
            raise HTTPException(409, "This entry belongs to an invoice.")
        db.delete(item)
        db.commit()

    @api.get("/invoices")
    def list_invoices(db=Depends(database)):
        return [books.row(i) for i in db.scalars(select(Invoice).order_by(Invoice.id.desc()).limit(300))]

    @api.post("/invoices", status_code=201)
    def add_invoice(data: books.InvoiceIn, db=Depends(database)):
        invoice = books.new_invoice(db, data)
        db.commit()
        return books.row(invoice)

    @api.get("/invoices/{invoice_id}")
    def show_invoice(invoice_id: int, db=Depends(database)):
        company = get_company(db)
        return {**books.row(find(db, Invoice, invoice_id)), "from": company.name}

    @api.patch("/invoices/{invoice_id}")
    def change_invoice(invoice_id: int, data: InvoiceChange, db=Depends(database)):
        invoice = find(db, Invoice, invoice_id)
        if invoice.status == "paid" or (data.status == "cancelled" and invoice.paid):
            raise HTTPException(409, "Money was already received for this invoice.")
        invoice.status = data.status
        db.commit()
        return books.row(invoice)

    @api.post("/invoices/{invoice_id}/payment")
    def pay_invoice(invoice_id: int, data: PaymentIn, db=Depends(database)):
        invoice = find(db, Invoice, invoice_id)
        try:
            books.receive(db, invoice, data.amount, data.day)
        except ValueError as e:
            raise HTTPException(409, str(e))
        db.commit()
        return books.row(invoice)

    @api.get("/tickets")
    def list_tickets(db=Depends(database)):
        details = {e.ticket_id: e.detail for e in db.scalars(select(Email).where(Email.ticket_id.is_not(None)))}
        return [{**books.row(t), "detail": details.get(t.id, "")} for t in db.scalars(select(Ticket).order_by(Ticket.id.desc()).limit(300))]

    @api.post("/tickets", status_code=201)
    def add_ticket(data: TicketIn, db=Depends(database)):
        ticket = Ticket(**data.model_dump())
        db.add(ticket)
        db.commit()
        return books.row(ticket)

    @api.patch("/tickets/{ticket_id}")
    def change_ticket(ticket_id: int, data: TicketChange, db=Depends(database)):
        ticket = find(db, Ticket, ticket_id)
        ticket.status = data.status
        if data.status == "answered":
            ticket.answered_at = now()
        if data.status == "open":
            ticket.reply = ""
        db.commit()
        return books.row(ticket)

    @api.get("/picture")
    def show_picture(picture: Picture = Depends(), db=Depends(database)):
        headers = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; font-src data:"}
        return Response(draw(picture, get_company(db).name), media_type="image/svg+xml", headers=headers)

    @api.get("/posts")
    def list_posts(db=Depends(database), place=Depends(office)):
        return {"webhook": bool(config.PUBLISH_WEBHOOK) and not place.guest, "posts": [books.row(p) for p in db.scalars(select(Post).order_by(Post.id.desc()).limit(200))]}

    @api.post("/posts/{post_id}/publish")
    def publish(post_id: int, data: PublishIn, db=Depends(database), place=Depends(office)):
        post = find(db, Post, post_id)
        if post.status == "published":
            raise HTTPException(409, "This post is already published.")
        if not data.by_hand:
            if place.guest or not config.PUBLISH_WEBHOOK:
                raise HTTPException(409, "Add PUBLISH_WEBHOOK in .env first, or post it by hand.")
            try:
                httpx.post(config.PUBLISH_WEBHOOK, timeout=30, json={
                    "id": post.id, "text": post.text, "picture_base64": data.png, "picture_name": f"post-{post.id}.png" if data.png else "",
                }).raise_for_status()
            except httpx.HTTPError as e:
                raise HTTPException(502, f"Not published. {providers.explain(e)}")
        post.status, post.published_at = "published", now()
        db.commit()
        return books.row(post)

    @api.delete("/posts/{post_id}", status_code=204)
    def delete_post(post_id: int, db=Depends(database)):
        db.delete(find(db, Post, post_id))
        db.commit()

    @api.get("/results")
    def show_results(days: int = Query(default=30, ge=1, le=365), db=Depends(database), place=Depends(office)):
        return results(db, place.llm.demo, days)

    @api.get("/connections")
    def connections(db=Depends(database)):
        return {"telegram": telegram.state(db), "github": github.state(db),
                "calls": {"on": calls.turned_on(db), "has_key": bool(settings.get(db, "calls_key"))}}

    @api.put("/telegram")
    def connect_telegram(data: TokenIn, db=Depends(database)):
        try:
            telegram.connect(db, data.token.strip())
        except telegram.TelegramError as e:
            raise HTTPException(422, str(e))
        return telegram.state(db)

    @api.delete("/telegram", status_code=204)
    def disconnect_telegram(db=Depends(database)):
        settings.drop(db, *telegram.KEYS)
        db.commit()

    @api.put("/github")
    def connect_github(data: RepoIn, db=Depends(database)):
        try:
            files = github.connect(db, data.token.strip(), data.repo)
        except github.GitHubError as e:
            raise HTTPException(422, str(e))
        return {**github.state(db), "files": files}

    @api.delete("/github", status_code=204)
    def disconnect_github(db=Depends(database)):
        settings.drop(db, *github.KEYS)
        db.commit()

    @api.get("/calls")
    def list_calls(db=Depends(database)):
        return [{c.key: getattr(call, c.key) for c in Call.__table__.columns if c.key != "key"} for call in db.scalars(select(Call).order_by(Call.id.desc()).limit(100))]

    @api.delete("/calls/{call_id}", status_code=204)
    def delete_call(call_id: int, db=Depends(database)):
        db.delete(find(db, Call, call_id))
        db.commit()

    @api.put("/phone")
    def switch_calls(data: SwitchIn, db=Depends(database)):
        settings.put(db, "calls_on", "yes" if data.on else "no")
        db.commit()
        return {"on": data.on}

    @api.post("/phone/key")
    def make_calls_key(db=Depends(database)):
        return {"key": calls.new_key(db)}

    @api.delete("/phone/key", status_code=204)
    def drop_calls_key(db=Depends(database)):
        settings.drop(db, "calls_key")
        db.commit()

    @api.get("/hunt")
    def show_hunt(db=Depends(database)):
        return hunt.state(db)

    @api.put("/hunt")
    def change_hunt(data: HuntIn, db=Depends(database)):
        if not set(data.countries) <= set(world.countries()) or not set(data.kinds) <= set(places.KINDS):
            raise HTTPException(422, "Choose countries and kinds from the list.")
        hunt.change(db, data.active, list(dict.fromkeys(data.countries)), list(dict.fromkeys(data.kinds)), data.per_day)
        hunter.wake.set()
        return hunt.state(db)

    @api.put("/map-server")
    def save_map_server(data: ServerIn, db=Depends(database)):
        settings.put(db, "map_server", data.url)
        hunt.get(db).next_at = None
        db.commit()
        hunter.wake.set()
        return {"ok": True}

    @api.delete("/map-server", status_code=204)
    def delete_map_server(db=Depends(database)):
        settings.drop(db, "map_server")
        db.commit()

    @api.get("/pulls")
    def list_pulls(db=Depends(database)):
        return db.scalars(select(PullRequest).order_by(PullRequest.id.desc()).limit(100)).all()

    @api.post("/pulls/{pull_id}/refresh")
    def refresh_pull(pull_id: int, db=Depends(database)):
        item = find(db, PullRequest, pull_id)
        try:
            github.refresh(db, item)
        except github.GitHubError as e:
            raise HTTPException(502, str(e))
        return item

    @api.post("/pulls/{pull_id}/retry")
    def retry_pull(pull_id: int, db=Depends(database), place=Depends(office)):
        item = find(db, PullRequest, pull_id)
        if item.status != "failed":
            raise HTTPException(409, "Only a failed one can be tried again.")
        item.status, item.detail = "queued", ""
        db.commit()
        place.worker.wake.set()
        return item

    @api.get("/routines")
    def list_routines(db=Depends(database)):
        return {"timezone": config.TIMEZONE, "routines": [books.row(r) for r in db.scalars(select(Routine).order_by(Routine.id))]}

    def save_routine(db, item, data):
        switched_on = data.active and not item.active
        for key, value in data.model_dump().items():
            setattr(item, key, value)
        if switched_on:
            # Only what comes in from now on, and not a time that has already passed today.
            item.started_at = routines.local_now()
            item.seen = routines.newest(db, item) if item.when in ("ticket", "lead") else 0
        db.commit()
        return books.row(item)

    @api.post("/routines", status_code=201)
    def add_routine(data: RoutineIn, db=Depends(database)):
        item = Routine(key=f"own-{time.time_ns()}", active=False)
        db.add(item)
        return save_routine(db, item, data)

    @api.put("/routines/{routine_id}")
    def change_routine(routine_id: int, data: RoutineIn, db=Depends(database)):
        return save_routine(db, find(db, Routine, routine_id), data)

    @api.post("/routines/{routine_id}/start")
    def start_routine(routine_id: int, db=Depends(database), place=Depends(office)):
        if db.scalar(select(Run.id).where(Run.status.in_(routines.BUSY)).limit(1)):
            raise HTTPException(409, "The team is still on another goal. Finish or stop it first.")
        run = routines.start(db, find(db, Routine, routine_id), routines.local_now())
        run.demo = place.llm.demo
        db.commit()
        return {"id": run.id}

    @api.delete("/routines/{routine_id}", status_code=204)
    def delete_routine(routine_id: int, db=Depends(database)):
        item = find(db, Routine, routine_id)
        if not item.key.startswith("own-"):
            raise HTTPException(409, "This one is built in. Switch it off instead.")
        db.delete(item)
        db.commit()

    def public(p):
        return {"id": p.id, "name": p.name, "kind": p.kind, "url": p.url, "model": p.model, "role": p.role, "active": p.active,
                "price_in": p.price_in, "price_out": p.price_out,
                "has_key": bool(p.key), "key_works": bool(unlock(p.key)) or not p.key}

    @api.get("/ai")
    def list_ai(db=Depends(database)):
        rows = db.scalars(select(AIProvider).order_by(AIProvider.position, AIProvider.id)).all()
        return {
            "presets": providers.PRESETS, "providers": [public(p) for p in rows],
            "from_env": [{"name": p.name, "model": p.model} for p in providers.from_env()],
        }

    @api.post("/ai/models")
    def list_models(data: ModelsIn, db=Depends(database)):
        key = data.key
        if not key and data.provider_id:
            saved = find(db, AIProvider, data.provider_id)
            # A saved key only goes to the address it was saved for.
            key = unlock(saved.key) if saved.url == data.url else ""
        try:
            return {"models": sorted(providers.connect(data.kind, "", data.url, key).models())}
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as e:
            raise HTTPException(422, providers.explain(e))

    @api.post("/ai", status_code=201)
    def add_ai(data: ProviderIn, db=Depends(database)):
        last = db.scalar(select(func.max(AIProvider.position))) or 0
        item = AIProvider(**data.model_dump(exclude={"key"}), key=lock(data.key.strip()), position=last + 1)
        db.add(item)
        db.commit()
        return public(item)

    @api.put("/ai/{provider_id}")
    def change_ai(provider_id: int, data: ProviderIn, db=Depends(database)):
        item = find(db, AIProvider, provider_id)
        if data.url != item.url and not data.key and item.key:
            raise HTTPException(422, "Paste the key again when you change the address.")
        for key, value in data.model_dump(exclude={"key"}).items():
            setattr(item, key, value)
        if data.key:
            item.key = lock(data.key.strip())
        item.changed_at = now()
        db.commit()
        return public(item)

    @api.post("/ai/{provider_id}/first")
    def first_ai(provider_id: int, db=Depends(database)):
        item = find(db, AIProvider, provider_id)
        item.position = (db.scalar(select(func.min(AIProvider.position))) or 0) - 1
        db.commit()
        return public(item)

    @api.delete("/ai/{provider_id}", status_code=204)
    def delete_ai(provider_id: int, db=Depends(database)):
        db.delete(find(db, AIProvider, provider_id))
        db.commit()

    @api.post("/ai/{provider_id}/test")
    def test_ai(provider_id: int, db=Depends(database)):
        item = find(db, AIProvider, provider_id)
        started = time.monotonic()
        try:
            answer = providers.connect(item.kind, item.name, item.url, unlock(item.key), item.model).complete(
                'Reply with one JSON object only, like {"approved": true, "score": 9, "feedback": "All good"}.', "Review this sentence: The sky is blue.",
            )
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, IndexError, TypeError) as e:
            return {"ok": False, "message": providers.explain(e)}
        try:
            Review.model_validate(parse_json(answer))
        except (ValidationError, ValueError, TypeError):
            return {"ok": False, "message": "It answers, but not in the form the agents need. Choose a stronger model."}
        return {"ok": True, "message": f"Works. It answered in {time.monotonic() - started:.1f} seconds."}

    return api
