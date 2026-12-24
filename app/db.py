from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, inspect, text
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app import config


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Money(TypeDecorator):
    """Kept as whole paisa, so sums are always exact."""

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else int((Decimal(str(value)) * 100).to_integral_value())

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value) / 100


class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    services: Mapped[str] = mapped_column(Text, default="")
    customers: Mapped[str] = mapped_column(Text, default="")
    facts: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(20), default="English")
    # When off, an email the agents approved still waits for the owner.
    auto_send: Mapped[bool] = mapped_column(Boolean, default=False)


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(primary_key=True)
    company: Mapped[str] = mapped_column(String(160), default="")
    person: Mapped[str] = mapped_column(String(120), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(20), default="added")
    status: Mapped[str] = mapped_column(String(20), default="new")
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    phone: Mapped[str] = mapped_column(String(60), default="")
    website: Mapped[str] = mapped_column(String(300), default="")
    address: Mapped[str] = mapped_column(String(300), default="")
    place_id: Mapped[str] = mapped_column(String(40), default="")
    # Two letters, like BD. Empty means the home country.
    country: Mapped[str] = mapped_column(String(2), default="")
    # The last time we wrote to them, by email or by phone.
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Run(Base):
    """One goal from the owner and everything the agents did for it."""

    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    goal: Mapped[str] = mapped_column(Text)
    # planning, running, waiting_owner, paused, done, stopped
    status: Mapped[str] = mapped_column(String(20), default="planning")
    plan: Mapped[str] = mapped_column(Text, default="")
    activity: Mapped[str] = mapped_column(String(200), default="")
    report: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    calls: Mapped[int] = mapped_column(Integer, default=0)
    demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # The routine that started this goal, or empty when the owner did.
    routine: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Routine(Base):
    __tablename__ = "routines"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    goal: Mapped[str] = mapped_column(Text)
    # daily, weekly, monthly, ticket or lead
    when: Mapped[str] = mapped_column(String(10))
    hour: Mapped[int] = mapped_column(Integer, default=9)
    weekday: Mapped[int] = mapped_column(Integer, default=0)
    day: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    # The newest ticket or lead this routine has dealt with.
    seen: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    brief: Mapped[str] = mapped_column(Text)
    agent: Mapped[str] = mapped_column(String(30))
    reviewer: Mapped[str] = mapped_column(String(30))
    depends_on: Mapped[list] = mapped_column(JSON, default=list)
    # queued, revising, in_review, waiting_owner, approved, rejected, skipped
    status: Mapped[str] = mapped_column(String(20), default="queued")
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    feedback: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    tries: Mapped[int] = mapped_column(Integer, default=0)
    owner_reason: Mapped[str] = mapped_column(Text, default="")


class Note(Base):
    """One line on a task's note sheet: who said what, and when."""

    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    author: Mapped[str] = mapped_column(String(30))
    # recalled, submitted, sent_back, approved, escalated, owner, system
    kind: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ToolUse(Base):
    """One tool an agent chose to use, and what came back."""

    __tablename__ = "tool_uses"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    # Which version of the work this belongs to, and whether it was for writing or reviewing it.
    version: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(10))
    agent: Mapped[str] = mapped_column(String(30))
    tool: Mapped[str] = mapped_column(String(30))
    why: Mapped[str] = mapped_column(Text, default="")
    arguments: Mapped[dict] = mapped_column(JSON)
    result: Mapped[str] = mapped_column(Text)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Memory(Base):
    __tablename__ = "memories"
    id: Mapped[int] = mapped_column(primary_key=True)
    agent: Mapped[str] = mapped_column(String(30), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    from_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    from_reviewer: Mapped[bool] = mapped_column(Boolean, default=False)
    # An agent's own note only counts after a reviewer has approved the task.
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Place(Base):
    """A business as the map describes it. Agents may add these as leads, but not change the facts."""

    __tablename__ = "places"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(160))
    phone: Mapped[str] = mapped_column(String(60), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    website: Mapped[str] = mapped_column(String(300), default="")
    address: Mapped[str] = mapped_column(String(300), default="")
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    country: Mapped[str] = mapped_column(String(2), default="")
    from_file: Mapped[bool] = mapped_column(Boolean, default=False)
    # The owner deleted this lead, so the search does not bring it back.
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    found_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class MapSearch(Base):
    __tablename__ = "map_searches"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    place_ids: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class MapTown(Base):
    __tablename__ = "map_towns"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    size: Mapped[str] = mapped_column(String(20))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


class Hunt(Base):
    """The automatic search for leads. There is one row."""

    __tablename__ = "hunts"
    id: Mapped[int] = mapped_column(primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    # Country codes. An empty list means the whole world.
    countries: Mapped[list] = mapped_column(JSON)
    kinds: Mapped[list] = mapped_column(JSON)
    per_day: Mapped[int] = mapped_column(Integer, default=20)
    cursor: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(300), default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    next_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    judged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HuntStep(Base):
    __tablename__ = "hunt_steps"
    id: Mapped[int] = mapped_column(primary_key=True)
    city: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2))
    kind: Mapped[str] = mapped_column(String(40))
    found: Mapped[int] = mapped_column(Integer)
    added: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class MapFile(Base):
    """Set when a whole map file was read in. Searches then stay inside the app."""

    __tablename__ = "map_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    places: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ExamResult(Base):
    """How an agent did on its exam task with a real model."""

    __tablename__ = "exam_results"
    agent: Mapped[str] = mapped_column(String(30), primary_key=True)
    passed: Mapped[bool] = mapped_column(Boolean)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    problems: Mapped[list] = mapped_column(JSON, default=list)
    feedback: Mapped[str] = mapped_column(Text, default="")
    document: Mapped[str] = mapped_column(Text, default="")
    calls: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class Notice(Base):
    """Something the owner was already told on Telegram."""

    __tablename__ = "notices"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AIProvider(Base):
    __tablename__ = "ai_providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(20))
    url: Mapped[str] = mapped_column(String(300))
    key: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str] = mapped_column(String(120))
    # both, worker or reviewer
    role: Mapped[str] = mapped_column(String(10), default="both")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Dollars for a million tokens, typed in by the owner.
    price_in: Mapped[float] = mapped_column(Float, default=0)
    price_out: Mapped[float] = mapped_column(Float, default=0)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Usage(Base):
    """One question to an AI service."""

    __tablename__ = "usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent: Mapped[str] = mapped_column(String(30))
    role: Mapped[str] = mapped_column(String(10))
    provider: Mapped[str] = mapped_column(String(60))
    model: Mapped[str] = mapped_column(String(120))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0)
    seconds: Mapped[float] = mapped_column(Float, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class PullRequest(Base):
    """A change to the connected GitHub repository."""

    __tablename__ = "pull_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(Integer, index=True)
    repo: Mapped[str] = mapped_column(String(200))
    branch: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    files: Mapped[list] = mapped_column(JSON)
    # queued, open, merged, closed, failed, not_sent
    status: Mapped[str] = mapped_column(String(12), default="queued")
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    url: Mapped[str] = mapped_column(String(300), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Job(Base):
    """An open position with what it needs."""

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    must: Mapped[list] = mapped_column(JSON)
    nice: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(60), default="")
    text: Mapped[str] = mapped_column(Text)
    # What the agents see: the CV without personal details.
    shown: Mapped[str] = mapped_column(Text)
    warning: Mapped[str] = mapped_column(String(200), default="")
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    points: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # new, interview, hired, rejected. Only the owner changes this.
    status: Mapped[str] = mapped_column(String(12), default="new")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Document(Base):
    """A file with company knowledge. level says who may use it: public, team or management."""

    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(10))
    pages: Mapped[int] = mapped_column(Integer)
    level: Mapped[str] = mapped_column(String(20), default="team")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Passage(Base):
    __tablename__ = "passages"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class MoneyEntry(Base):
    """Money that came in or went out."""

    __tablename__ = "money"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    direction: Mapped[str] = mapped_column(String(3))
    category: Mapped[str] = mapped_column(String(60))
    amount: Mapped[Decimal] = mapped_column(Money)
    note: Mapped[str] = mapped_column(String(300), default="")
    receipt: Mapped[bool] = mapped_column(Boolean, default=False)
    invoice_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(200), default="")
    lines: Mapped[list] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(Text, default="")
    # draft, sent, paid, cancelled
    status: Mapped[str] = mapped_column(String(12), default="draft")
    paid: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    day: Mapped[date] = mapped_column(Date)
    due: Mapped[date] = mapped_column(Date)
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Staff(Base):
    __tablename__ = "staff"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    job: Mapped[str] = mapped_column(String(120))
    pay: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    joined: Mapped[date | None] = mapped_column(Date, nullable=True)
    leave_left: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(300), default="")


class Thing(Base):
    """Devices, licences, hosting and supplies."""

    __tablename__ = "things"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    reorder_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renews_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    supplier: Mapped[str] = mapped_column(String(160), default="")
    note: Mapped[str] = mapped_column(String(300), default="")


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    customer: Mapped[str] = mapped_column(String(160), default="")
    # planned, running, waiting, done
    status: Mapped[str] = mapped_column(String(12), default="planned")
    due: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    person: Mapped[str] = mapped_column(String(120))
    company: Mapped[str] = mapped_column(String(160), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    message: Mapped[str] = mapped_column(Text)
    # open, ready (a reply waits to be sent), answered, closed
    status: Mapped[str] = mapped_column(String(12), default="open")
    reply: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Call(Base):
    __tablename__ = "calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(110), unique=True)
    # web is the call page of this app, phone is a call another voice agent reported.
    source: Mapped[str] = mapped_column(String(10))
    language: Mapped[str] = mapped_column(String(20), default="")
    lines: Mapped[list] = mapped_column(JSON)
    person: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(60), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="open")
    ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Post(Base):
    __tablename__ = "posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    author: Mapped[str] = mapped_column(String(30))
    text: Mapped[str] = mapped_column(Text, default="")
    picture: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # ready, published
    status: Mapped[str] = mapped_column(String(12), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Email(Base):
    __tablename__ = "emails"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    lead_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_address: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    # queued, sending, sent, failed, not_sent
    status: Mapped[str] = mapped_column(String(20), default="queued")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


# Columns that were added to tables after the first version.
ADDED = {
    "leads": {"phone": "VARCHAR(60) NOT NULL DEFAULT ''", "website": "VARCHAR(300) NOT NULL DEFAULT ''",
              "address": "VARCHAR(300) NOT NULL DEFAULT ''", "place_id": "VARCHAR(40) NOT NULL DEFAULT ''",
              "country": "VARCHAR(2) NOT NULL DEFAULT ''"},
    "places": {"country": "VARCHAR(2) NOT NULL DEFAULT ''", "dismissed": "BOOLEAN NOT NULL DEFAULT FALSE", "from_file": "BOOLEAN NOT NULL DEFAULT FALSE"},
    "emails": {"ticket_id": "INTEGER"},
    "memories": {"from_reviewer": "BOOLEAN NOT NULL DEFAULT FALSE"},
    "ai_providers": {"price_in": "FLOAT NOT NULL DEFAULT 0", "price_out": "FLOAT NOT NULL DEFAULT 0"},
    "runs": {"routine": "VARCHAR(80) NOT NULL DEFAULT ''"},
}


def add_missing_columns(engine):
    """Bring a database of an earlier version up to date without touching what is in it."""
    look = inspect(engine)
    with engine.begin() as connection:
        for table, columns in ADDED.items():
            have = {c["name"] for c in look.get_columns(table)}
            for name, kind in columns.items():
                if name not in have:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"))
                    if name == "from_file":
                        connection.execute(text("UPDATE places SET from_file = TRUE WHERE EXISTS (SELECT 1 FROM map_files)"))


def make_session_factory(url=None):
    url = url or config.DATABASE_URL
    args = {"check_same_thread": False, "timeout": 15} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=args, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    add_missing_columns(engine)
    return sessionmaker(engine, expire_on_commit=False)


def get_company(db):
    company = db.get(Company, 1)
    if company is None:
        company = Company(id=1, name=config.COMPANY_NAME)
        db.add(company)
        db.commit()
    return company
