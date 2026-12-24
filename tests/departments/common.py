"""The same full check for every agent. Each department file adds its own answers and extra tests."""

import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from unittest.mock import patch

from sqlalchemy import select

from app import settings
from app.connect import github
from app.db import Company, Job, Lead, MapFile, Memory, MoneyEntry, Note, Place, Project, Run, Staff, Task, Thing, Ticket, ToolUse, make_session_factory
from app.office import documents, hiring
from app.office.books import InvoiceIn, Line, new_invoice
from app.team.agents import AGENTS, DEPARTMENTS
from app.team.engine import Engine, Review
from app.team.exam import examine
from app.team.exam_tasks import COMPANY, LEADS
from app.team.tools import TOOLS, tools_for
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, use, work

SENT_BACK = Review(approved=False, score=4, feedback="Name the exact next step.")
TOOL_USES = {
    "calculator": (dict(expression="1200 * 3"), "= 3600"),
    "search_memory": (dict(query="clinic owners"), "Clinic owners answer in the evening"),
    "search_documents": (dict(query="paid leave"), "[Leave policy, part 1]"),
    "read_task": (dict(number=1), "The first finished document"),
    "list_leads": (dict(query="rina"), "Rina Fashion"),
    "read_lead": (dict(id=2), "Wants patients to book online"),
    "find_businesses": (dict(kind="dentist", place="Khulna"), "Rupsha Dental"),
    "book_summary": (dict(month="2026-12"), '"came_in": 12500'),
    "read_records": (dict(table="things"), "more_pages"),
    "run_code": (dict(code="print(sum(range(5)))"), "10"),
    "list_code": (dict(folder="app"), "app/prices.py"),
    "read_code": (dict(path="app/prices.py"), "return 25000 if pages"),
    "list_candidates": ({}, "1. Knows Python (must)"),
    "read_cv": (dict(id=1), "Built two shops with Python"),
    "remember": (dict(text="Short offers get faster answers."), "Noted"),
}


FILES = {"app/prices.py": "def price(pages):\n    return 25000 if pages <= 5 else 25000 + (pages - 5) * 3000\n", "README.md": "# Shop\n"}


def fake_github(token, method, path, data=None, raw=False):
    if "/git/trees/" in path:
        return {"tree": [{"path": p, "type": "blob", "size": len(t), "mode": "100644"} for p, t in FILES.items()]}
    return FILES.get(path.split("/contents/")[-1].split("?")[0])


def tool_use(agent, name):
    arguments, result = TOOL_USES[name]
    if name == "read_records" and agent.records:
        table = agent.records[0]
        return dict(table=table), RECORD_SAMPLES[table]
    return arguments, result


RECORD_SAMPLES = {
    "money": "First half of the website", "invoices": "NX-0001", "salaries": '"pay": 30000', "staff": "Rafi", "things": "Laptop",
    "projects": "Clinic booking site", "tickets": "The page is slow",
}


@dataclass
class Case:
    good: str
    bad: str
    sums: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    bad_actions: list = field(default_factory=list)


@contextmanager
def office():
    with tempfile.TemporaryDirectory() as folder:
        sessions = make_session_factory(f"sqlite:///{folder}/office.db")
        with sessions() as db:
            db.add(Company(id=1, **COMPANY))
            db.add_all([Lead(**lead) for lead in LEADS])
            db.add(Memory(agent="support_manager", text="Clinic owners answer in the evening.", active=True))
            db.add(MoneyEntry(day=date(2026, 12, 2), direction="in", category="Website", amount=12500, note="First half of the website", receipt=True))
            db.add(Staff(name="Rafi", job="Developer", pay=30000))
            db.add(Thing(name="Laptop", kind="device", quantity=4))
            db.add(Project(name="Clinic booking site", customer="Khulna Dental", status="running"))
            db.add(Ticket(person="Dr Hasan", email="hasan@example.com", message="The page is slow since Monday"))
            new_invoice(db, InvoiceIn(customer="Khulna Dental", lines=[Line(name="Website", quantity=1, price=25000)]))
            documents.add_text(db, "Leave policy", "Everyone gets 14 days of paid leave a year.")
            db.add(MapFile(id=1, name="sample", places=1))
            db.add(Place(id="node/1", kind="dentist", name="Rupsha Dental", phone="01900000000", lat=22.82, lon=89.55, from_file=True))
            db.add(Job(id=1, title="Developer", must=["Knows Python"], nice=[]))
            db.flush()
            hiring.add(db, db.get(Job, 1), "Rina Das\nPhone: 01700000009\nBuilt two shops with Python in 2024")
            for key, value in zip(github.KEYS, ("token", "nexora/shop", "main")):
                settings.put(db, key, value)
            db.commit()
        with patch.object(github, "call", fake_github):
            yield sessions
        sessions.kw["bind"].dispose()


def run_goal(sessions, *answers, goal="Do good work for a clinic in Khulna"):
    llm = FakeLLM(*answers)
    engine = Engine(sessions, llm)
    with sessions() as db:
        run = Run(goal=goal)
        db.add(run)
        db.commit()
    while engine.step(run.id):
        pass
    db = sessions()
    tasks = db.scalars(select(Task).where(Task.run_id == run.id).order_by(Task.number)).all()
    return db, db.get(Run, run.id), tasks, llm


def sums(case):
    return [use("calculator", expression=s) for s in case.sums] + ([use("run_code", code="print(1)")] if "```python\ndef" in case.good else [])


def check_agent(key, case):
    check_cycle(key, case)
    check_tools(key)
    check_exam(key, case)


def reviewer_sums(agent):
    return [type_step("calculator", expression="2 + 2")] if agent.must_calculate else []


def type_step(tool, **arguments):
    from app.team.engine import ReviewStep
    return ReviewStep(tool=tool, arguments=arguments)


def check_cycle(key, case):
    """Work, sent back with feedback, improved, approved, reported."""
    agent = AGENTS[key]
    reviewer = AGENTS[agent.reviewer]
    with office() as sessions:
        first = [*sums(case), work("The first version, still too thin.")]
        second = [*sums(case), work(case.good, case.actions)]
        db, run, (task,), llm = run_goal(
            sessions, plan((key, [])), *first, *reviewer_sums(agent), SENT_BACK, *second, *reviewer_sums(agent), GOOD,
            *([] if any(a.type == "send_email" for a in case.actions) else [REPORT]),
        )
        assert run.error == "", run.error
        assert task.version == 2 and task.output["document"] == case.good
        assert task.status == ("waiting_owner" if any(a.type == "send_email" for a in case.actions) else "approved")
        writing = llm.asked[1]
        assert f"You are the {agent.name} agent" in writing[1] and agent.job in writing[1]
        assert COMPANY["facts"] in writing[2]
        improving = llm.asked[1 + len(first) + len(reviewer_sums(agent)) + 1]
        assert "Name the exact next step." in improving[2]
        marking = next(a for a in llm.asked if a[0] == "reviewer")
        assert f"You are the {reviewer.name} agent" in marking[1]
        assert all(check in marking[1] for check in agent.checks)
        kinds = [n.kind for n in db.scalars(select(Note).where(Note.task_id == task.id, Note.kind != "recalled").order_by(Note.id))]
        assert kinds[:4] == ["submitted", "sent_back", "submitted", "approved"]
        db.close()


def check_tools(key):
    """Every tool the agent has works, and every other tool is refused."""
    agent = AGENTS[key]
    mine = tools_for(agent, reviewing=False)
    with office() as sessions:
        steps = [use(name, **tool_use(agent, name)[0]) for name in mine]
        db, run, tasks, _ = run_goal(
            sessions, plan(("qc_inspector", []), (key, [])), work("The first finished document of this goal"), GOOD,
            *steps, work("The finished document 2026"), *reviewer_sums(agent), GOOD, REPORT,
        )
        assert run.status == "done", run.error
        used = db.scalars(select(ToolUse).where(ToolUse.task_id == tasks[1].id, ToolUse.role == "worker").order_by(ToolUse.id)).all()
        assert [u.tool for u in used] == mine
        for u in used:
            assert u.ok and tool_use(agent, u.tool)[1] in u.result, (u.tool, u.result)
        db.close()
    for name in set(TOOLS) - set(mine):
        with office() as sessions:
            db, run, _, _ = run_goal(sessions, plan((key, [])), use(name, **TOOL_USES[name][0]))
            assert "there is no tool" in run.error
            db.close()


def check_exam(key, case):
    """The exam accepts a right answer and catches a wrong one, whatever the examiner says."""
    result = examine(FakeLLM(*sums(case), work(case.good, case.actions), GOOD), key)
    assert result.passed, (key, result.problems)
    result = examine(FakeLLM(*sums(case), work(case.bad, case.bad_actions), GOOD), key)
    assert not result.passed and result.problems, f"{key}: the wrong answer passed"


def staff(department):
    return {a.key for d in DEPARTMENTS if d.key == department for a in d.agents}
