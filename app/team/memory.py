"""What the agents keep from earlier work, and which of it fits the task at hand."""
from sqlalchemy import select

from app.db import Memory
from app.office import documents

SHOWN = 10
OWNER_ALWAYS = 3
LOOK_AT = 500
LONGEST = 600


def keep(db, task, demo, text, **who):
    """Save one lesson about a task. From the owner it counts at once, from a reviewer after approval."""
    text = text.strip()
    if text:
        db.add(Memory(agent=task.agent, task_id=task.id, text=f"On \"{task.title}\" {text[:LONGEST]}", active="from_owner" in who, demo=demo, **who))


def count_from_now(db, task):
    """The task is approved, so its notes count. A note that says the same as an older one takes its place."""
    for note in db.scalars(select(Memory).where(Memory.task_id == task.id, Memory.active.is_(False)).order_by(Memory.id)).all():
        same = select(Memory).where(Memory.agent == note.agent, Memory.demo == note.demo, Memory.text == note.text, Memory.active, Memory.from_owner.is_(False))
        for older in db.scalars(same).all():
            db.delete(older)
        note.active = True
        db.flush()


def pick(db, agent, demo, about, only_owner=False):
    """The notes one agent gets with a task: the owner's newest words, then what fits the task best, then the newest."""
    wanted = select(Memory).where(Memory.agent == agent, Memory.active, Memory.demo == demo)
    if only_owner:
        wanted = wanted.where(Memory.from_owner)
    notes, seen = [], set()
    for m in db.scalars(wanted.order_by(Memory.id.desc()).limit(LOOK_AT)):
        if m.text not in seen:
            seen.add(m.text)
            notes.append(m)
    if len(notes) > SHOWN:
        scores = documents.fit([m.text for m in notes], about, 60)
        first = [m for m in notes if m.from_owner][:OWNER_ALWAYS]
        fitting = [notes[i] for i in sorted(range(len(notes)), key=lambda i: -scores[i]) if scores[i] > 0]
        notes = list(dict.fromkeys(first + fitting + notes))[:SHOWN]
    return sorted(notes, key=lambda m: (not m.from_owner, -m.id))


def lines(notes):
    says = {True: "From the owner: ", False: ""}
    return "\n".join(f"- {says[m.from_owner]}{'From your reviewer: ' if m.from_reviewer else ''}{' '.join(m.text.split())}" for m in notes)
