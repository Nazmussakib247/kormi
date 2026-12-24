"""Work that starts without the owner: at a set time, or when something happens."""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app import config
from app.db import Lead, Routine, Run, Ticket, get_company, now

log = logging.getLogger("kormi.routines")

BUSY = ("planning", "running", "paused")
# key, name, when, hour, weekday (0 is Monday), day of the month, goal
FIRST_ROUTINES = [
    ("tickets", "Answer new tickets", "ticket", 0, 0, 1,
     "Answer every open support ticket. Read each one in the records first. If a ticket needs a decision from the owner, say so in the reply and promise nothing."),
    ("new_leads", "Look at new leads", "lead", 0, 0, 1,
     "Score the new leads in the list. Then write a first email or WhatsApp message to each one that fits well and may be contacted."),
    ("follow_up", "Follow up with leads", "daily", 9, 0, 1,
     "Find leads we contacted 3 or more days ago that have not become customers. Write one short, polite follow-up to each. If there are none, say so and stop."),
    ("weekly_post", "Write the post of the week", "weekly", 10, 6, 1,
     "Write one useful social media post with a picture for our target customers. Do not repeat a topic from earlier posts."),
    ("week_report", "Report on the week", "weekly", 17, 3, 1,
     "Write a short report on this week from the records: open tickets, projects that are late or due soon, unpaid invoices, renewals and low stock. Name the 3 things the owner should do next."),
    ("month_end", "Close the month", "monthly", 10, 0, 1,
     "Prepare the financial report for last month from the records: income, spending by category, result, unpaid invoices and spending without a receipt. Then have it audited."),
]


def local_now():
    return datetime.now(ZoneInfo(config.TIMEZONE)).replace(tzinfo=None)


def set_up(db):
    """Add the built-in routines once. They stay off until the owner switches them on."""
    have = set(db.scalars(select(Routine.key)))
    for key, name, when, hour, weekday, day, goal in FIRST_ROUTINES:
        if key not in have:
            db.add(Routine(key=key, name=name, when=when, hour=hour, weekday=weekday, day=day, goal=goal))
    db.commit()


def last_due(routine, moment):
    """The latest time this routine should have started, at or before the given moment."""
    due = moment.replace(hour=routine.hour, minute=0, second=0, microsecond=0)
    if routine.when == "daily":
        return due if due <= moment else due - timedelta(days=1)
    if routine.when == "weekly":
        due -= timedelta(days=(moment.weekday() - routine.weekday) % 7)
        return due if due <= moment else due - timedelta(days=7)
    due = due.replace(day=routine.day)
    if due > moment:
        due = (due.replace(day=1) - timedelta(days=1)).replace(day=routine.day)
    return due


def newest(db, routine):
    """The number of the newest item waiting for an event routine, or 0."""
    if routine.when == "ticket":
        return db.scalar(select(func.max(Ticket.id)).where(Ticket.status == "open")) or 0
    # Leads the owner typed in or imported are the owner's to start on.
    return db.scalar(select(func.max(Lead.id)).where(Lead.status == "new", Lead.source == "contact form")) or 0


def is_due(db, routine, moment):
    if routine.when in ("ticket", "lead"):
        return newest(db, routine) > routine.seen
    # A missed time is made up once, but only on the same day. Yesterday's follow-up is no use today.
    due = last_due(routine, moment)
    return due.date() == moment.date() and (routine.started_at is None or routine.started_at < due)


def start(db, routine, moment):
    if routine.when in ("ticket", "lead"):
        routine.seen = newest(db, routine)
    routine.started_at = moment
    run = Run(goal=routine.goal, routine=routine.name)
    db.add(run)
    db.flush()
    return run


def start_due(sessions, moment=None):
    """Start at most one routine, and only when the team is free."""
    moment = moment or local_now()
    with sessions() as db:
        if db.scalar(select(Run.id).where(Run.status.in_(BUSY)).limit(1)) or not get_company(db).services:
            return None
        day_ago = now() - timedelta(days=1)
        started = db.scalar(select(func.count()).select_from(Run).where(Run.routine != "", Run.created_at > day_ago)) or 0
        if started >= config.MAX_ROUTINES_PER_DAY:
            return None
        for routine in db.scalars(select(Routine).where(Routine.active).order_by(Routine.id)):
            if is_due(db, routine, moment):
                run = start(db, routine, moment)
                db.commit()
                log.info("Routine %s started goal %s", routine.key, run.id)
                return run.id
    return None
