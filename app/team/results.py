"""How well the agents work and what they cost, counted from what really happened."""

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select

from app.db import Note, Run, Task, Usage, now
from app.team.agents import AGENTS


def share(part, whole):
    return round(100 * part / whole) if whole else None


def results(db, demo, days=30):
    since = now() - timedelta(days=days)
    runs = db.scalars(select(Run).where(Run.created_at >= since, Run.demo == demo)).all()
    ids = [r.id for r in runs]
    tasks = db.scalars(select(Task).where(Task.run_id.in_(ids))).all() if ids else []
    notes = db.scalars(select(Note).where(Note.run_id.in_(ids), Note.task_id.is_not(None))).all() if ids else []
    usage = db.scalars(select(Usage).where(Usage.created_at >= since)).all()

    by_task = defaultdict(list)
    for n in notes:
        by_task[n.task_id].append(n)
    agents = defaultdict(lambda: defaultdict(float))
    for t in tasks:
        a, story = agents[t.agent], by_task[t.id]
        reviews = [n for n in story if n.kind in ("sent_back", "approved")]
        a["files"] += 1
        a["approved"] += t.status == "approved"
        a["rejected"] += t.status == "rejected"
        a["sent_back"] += sum(n.kind == "sent_back" for n in story)
        a["owner_changes"] += sum(n.author == "owner" and not n.text.startswith(("Approved.", "Rejected.")) for n in story)
        if reviews:
            a["reviewed"] += 1
            a["first_time"] += reviews[0].kind == "approved"
            a["score_sum"] += reviews[0].score or 0
    for u in usage:
        a = agents[u.agent]
        a["calls"] += 1
        a["failed_calls"] += not u.ok
        a["tokens"] += u.tokens_in + u.tokens_out
        a["cost"] += u.cost
        a["seconds"] += u.seconds

    rows = []
    for key, a in agents.items():
        rows.append({
            "agent": key, "name": AGENTS[key].name if key in AGENTS else key,
            **{k: int(a[k]) for k in ("files", "approved", "rejected", "sent_back", "owner_changes", "calls", "failed_calls", "tokens")},
            "first_time": share(a["first_time"], a["reviewed"]),
            "first_score": round(a["score_sum"] / a["reviewed"], 1) if a["reviewed"] else None,
            "cost": round(a["cost"], 4), "seconds_per_call": round(a["seconds"] / a["calls"], 1) if a["calls"] else None,
        })
    rows.sort(key=lambda r: (-r["files"], -r["calls"]))
    total = lambda k: sum(a[k] for a in agents.values())
    services = defaultdict(lambda: [0, 0, 0, 0.0])
    for u in usage:
        s = services[f"{u.provider}, {u.model}"]
        s[0] += 1
        s[1] += not u.ok
        s[2] += u.tokens_in + u.tokens_out
        s[3] += u.cost
    return {
        "days": days, "goals": len(runs), "goals_finished": sum(r.status == "done" for r in runs), "started_alone": sum(bool(r.routine) for r in runs),
        "files": len(tasks), "files_approved": int(total("approved")), "first_time": share(total("first_time"), total("reviewed")),
        "first_score": round(total("score_sum") / total("reviewed"), 1) if total("reviewed") else None, "sent_back": int(total("sent_back")),
        "calls": len(usage), "tokens": int(total("tokens")), "cost": round(total("cost"), 4),
        "agents": rows, "services": [{"name": k, "calls": v[0], "failed": v[1], "tokens": v[2], "cost": round(v[3], 4)} for k, v in services.items()],
    }
