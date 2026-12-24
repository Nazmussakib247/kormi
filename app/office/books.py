"""The company's own records. Every sum here is worked out by code, not by a model."""

import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import String, cast, or_, select

from app.db import Document, Invoice, MoneyEntry, Project, Staff, Thing, Ticket

ZERO = Decimal(0)
Amount = Field(ge=0, le=10**12, decimal_places=2)


class MoneyIn(BaseModel):
    day: date
    direction: Literal["in", "out"]
    category: str = Field(min_length=1, max_length=60)
    amount: Decimal = Field(gt=0, le=10**12, decimal_places=2)
    note: str = Field(default="", max_length=300)
    receipt: bool = False


class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    job: str = Field(min_length=1, max_length=120)
    pay: Decimal = Amount
    joined: date | None = None
    leave_left: int = Field(default=0, ge=0, le=365)
    active: bool = True
    note: str = Field(default="", max_length=300)


class ThingIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: Literal["device", "licence", "hosting", "supply", "other"]
    quantity: int = Field(default=1, ge=0, le=10**6)
    reorder_at: int | None = Field(default=None, ge=0, le=10**6)
    renews_on: date | None = None
    cost: Decimal | None = Field(default=None, ge=0, le=10**12, decimal_places=2)
    supplier: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=300)


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    customer: str = Field(default="", max_length=160)
    status: Literal["planned", "running", "waiting", "done"] = "planned"
    due: date | None = None
    note: str = Field(default="", max_length=3000)


class Line(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0, le=10**6, decimal_places=2)
    price: Decimal = Field(ge=0, le=10**12, decimal_places=2)


class InvoiceIn(BaseModel):
    customer: str = Field(min_length=1, max_length=160)
    email: EmailStr | Literal[""] = ""
    lines: list[Line] = Field(min_length=1, max_length=40)
    due_days: int = Field(default=14, ge=0, le=365)
    note: str = Field(default="", max_length=1000)


# Tables the owner fills in by hand.
TABLES = {"money": (MoneyEntry, MoneyIn), "staff": (Staff, StaffIn), "things": (Thing, ThingIn), "projects": (Project, ProjectIn)}
SEARCH = {
    "money": (MoneyEntry, ("category", "note", "day")), "invoices": (Invoice, ("number", "customer", "status", "note")),
    "staff": (Staff, ("name", "job", "note")), "salaries": (Staff, ("name", "job", "note")),
    "things": (Thing, ("name", "kind", "supplier", "note")), "projects": (Project, ("name", "customer", "status", "note")),
    "tickets": (Ticket, ("person", "company", "message", "status")),
}


def total(invoice):
    return sum((Decimal(l["quantity"]) * Decimal(l["price"]) for l in invoice.lines), ZERO).quantize(Decimal("0.01"))


def plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value.isoformat() if hasattr(value, "isoformat") else value


def row(item):
    found = {c.key: plain(getattr(item, c.key)) for c in item.__table__.columns}
    if isinstance(item, Invoice):
        found["total"] = plain(total(item))
        found["still_due"] = plain(total(item) - item.paid) if item.status in ("draft", "sent") else 0
        found["late"] = item.status == "sent" and item.due < date.today()
    return found


def new_invoice(db, data, day=None, task_id=None):
    day = day or date.today()
    last = db.scalar(select(Invoice.id).order_by(Invoice.id.desc()).limit(1)) or 0
    invoice = Invoice(
        number=f"NX-{last + 1:04d}", customer=data.customer, email=data.email, note=data.note, paid=ZERO, status="draft",
        lines=[{"name": l.name, "quantity": str(l.quantity), "price": str(l.price)} for l in data.lines],
        day=day, due=day + timedelta(days=data.due_days), task_id=task_id,
    )
    db.add(invoice)
    db.flush()
    return invoice


def receive(db, invoice, amount, day=None):
    """Write down a payment on an invoice, in the invoice and in the money book."""
    if invoice.status not in ("draft", "sent"):
        raise ValueError("This invoice is already closed.")
    if amount <= 0 or amount > total(invoice) - invoice.paid:
        raise ValueError("The payment must be more than 0 and not more than what is still due.")
    invoice.paid += amount
    invoice.status = "paid" if invoice.paid == total(invoice) else "sent"
    db.add(MoneyEntry(
        day=day or date.today(), direction="in", category="Invoice", amount=amount,
        note=f"{invoice.number}, {invoice.customer}", receipt=True, invoice_id=invoice.id,
    ))


def month_range(month):
    year, number = (int(p) for p in month.split("-")) if month else (date.today().year, date.today().month)
    first = date(year, number, 1)
    return first, date(year + number // 12, number % 12 + 1, 1)


def summary(db, month=""):
    first, after = month_range(month)
    entries = db.scalars(select(MoneyEntry).where(MoneyEntry.day >= first, MoneyEntry.day < after)).all()
    sums, categories = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for e in entries:
        sums[e.direction] += e.amount
        if e.direction == "out":
            categories[e.category] += e.amount
            sums["no_receipt"] += ZERO if e.receipt else e.amount
    everything = db.execute(select(MoneyEntry.direction, MoneyEntry.amount).where(MoneyEntry.day < after)).all()
    invoices = [i for i in db.scalars(select(Invoice).where(Invoice.status == "sent"))]
    staff = db.scalars(select(Staff).where(Staff.active)).all()
    things = db.scalars(select(Thing)).all()
    soon = date.today() + timedelta(days=45)
    return {
        "month": first.strftime("%Y-%m"),
        "came_in": plain(sums["in"]), "went_out": plain(sums["out"]), "result": plain(sums["in"] - sums["out"]),
        "spent_by_category": {k: plain(v) for k, v in sorted(categories.items(), key=lambda c: -c[1])},
        "spent_without_receipt": plain(sums["no_receipt"]),
        "balance_at_end_of_month": plain(sum((a if d == "in" else -a for d, a in everything), ZERO)),
        "unpaid_invoices": [{"number": i.number, "customer": i.customer, "still_due": plain(total(i) - i.paid), "due": i.due.isoformat(), "late": i.due < date.today()} for i in invoices],
        "still_to_receive": plain(sum((total(i) - i.paid for i in invoices), ZERO)),
        "monthly_salaries": plain(sum((s.pay for s in staff), ZERO)), "people": len(staff),
        "renewals_in_45_days": [{"name": t.name, "renews_on": t.renews_on.isoformat(), "cost": plain(t.cost)} for t in things if t.renews_on and t.renews_on <= soon],
        "low_stock": [{"name": t.name, "quantity": t.quantity, "reorder_at": t.reorder_at} for t in things if t.reorder_at is not None and t.quantity <= t.reorder_at],
    }


def search(db, table, query="", page=1, size=20):
    model, fields = SEARCH[table]
    found = select(model).order_by(model.id.desc())
    if query:
        found = found.where(or_(*[cast(getattr(model, f), String).ilike(f"%{query}%") for f in fields]))
    items = db.scalars(found.offset((page - 1) * size).limit(size + 1)).all()
    rows = [row(i) for i in items[:size]]
    if table == "staff":
        for r in rows:
            del r["pay"]
    return json.dumps({table: rows, "more_pages": len(items) > size}, ensure_ascii=False)


def at_a_glance(db):
    """One line for the CEO, so the plan fits what is really there."""
    count = lambda model, *where: len(db.scalars(select(model.id).where(*where)).all())
    return (
        f"In the records: {count(Ticket, Ticket.status == 'open')} open tickets, {count(Invoice, Invoice.status == 'sent')} unpaid invoices, "
        f"{count(MoneyEntry)} money entries, {count(Staff, Staff.active)} staff, {count(Thing)} things, "
        f"{count(Project, Project.status != 'done')} open projects, {count(Document)} company documents."
    )
