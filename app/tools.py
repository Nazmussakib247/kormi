import ast
import json
import operator
import re
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import or_, select

from app import books, documents, github, hiring, places, sandbox, world
from app.agents import AGENTS
from app.db import Candidate, Lead, Memory, Run, Task, now

RESULT_LIMIT = 10000
PART_SIZE = 8000
MEMORIES_PER_TASK = 3


class ToolError(Exception):
    """A message the agent can read and act on."""


OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def round_half_up(value, digits=Decimal(0)):
    if digits != int(digits) or not 0 <= digits <= 10:
        raise ToolError("round takes 0 to 10 decimal places")
    return value.quantize(Decimal(1).scaleb(-int(digits)), rounding=ROUND_HALF_UP)


FUNCTIONS = {"sum": lambda *n: sum(n, Decimal(0)), "min": min, "max": max, "abs": abs, "round": round_half_up}


def evaluate(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
        return OPERATORS[type(node.op)](evaluate(node.operand))
    if isinstance(node, ast.BinOp):
        left, right = evaluate(node.left), evaluate(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > 100 or abs(left) > 10**9:
                raise ToolError("that power is too large")
            return left ** right
        if type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and not node.keywords:
        args = node.args
        if len(args) == 1 and isinstance(args[0], (ast.List, ast.Tuple)):
            args = args[0].elts
        return FUNCTIONS[node.func.id](*[evaluate(a) for a in args])
    raise ToolError("use only numbers, + - * / // % **, brackets, and sum, min, max, abs, round")


def calculate(expression):
    """Work out a sum without running it as code. Decimal keeps money exact."""
    # Bangla digits work too.
    expression = "".join(str(int(c)) if c.isdecimal() else c for c in expression.strip())
    try:
        value = evaluate(ast.parse(expression, mode="eval").body)
    except ToolError:
        raise
    except (SyntaxError, ValueError, TypeError, RecursionError, MemoryError):
        raise ToolError("that is not a sum I can read. Write it like (3*100 + 250) * 1.15, without commas or units")
    except ArithmeticError:
        raise ToolError("that sum has no answer, for example because it divides by zero")
    if not value.is_finite() or abs(value) >= Decimal(10) ** 17:
        raise ToolError("the result is too large")
    text = f"{round(value, 10):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def words(text):
    return {w for w in re.split(r"[\s.,;:!?()\[\]{}\"'।|*#`/\\-]+", text.lower()) if len(w) > 1}


class CalculatorIn(BaseModel):
    expression: str = Field(min_length=1, max_length=500)


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=200)


class DocumentsIn(BaseModel):
    query: str = Field(min_length=2, max_length=200)


class RememberIn(BaseModel):
    text: str = Field(min_length=10, max_length=300)


class ReadTaskIn(BaseModel):
    number: int
    part: int = Field(default=1, ge=1, le=50)


class ListLeadsIn(BaseModel):
    query: str = Field(default="", max_length=100)
    page: int = Field(default=1, ge=1, le=100)


class ReadLeadIn(BaseModel):
    id: int


class BookSummaryIn(BaseModel):
    month: str = Field(default="", pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")


class ReadRecordsIn(BaseModel):
    table: str
    query: str = Field(default="", max_length=100)
    page: int = Field(default=1, ge=1, le=100)


class ListCodeIn(BaseModel):
    folder: str = Field(default="", max_length=200)


class ReadCodeIn(BaseModel):
    path: str = Field(min_length=1, max_length=200)
    part: int = Field(default=1, ge=1, le=50)


class NothingIn(BaseModel):
    pass


class ReadCvIn(BaseModel):
    id: int
    part: int = Field(default=1, ge=1, le=50)


class RunCodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=20000)


class FindBusinessesIn(BaseModel):
    kind: str = Field(min_length=2, max_length=40)
    place: str = Field(min_length=2, max_length=80)
    page: int = Field(default=1, ge=1, le=10)


def calculator(ctx, data):
    return f"{data.expression.strip()} = {calculate(data.expression)}"


def search_memory(ctx, data):
    """Look through saved lessons and the approved work of earlier goals."""
    wanted = words(data.query)
    found = []
    for m in ctx.db.scalars(select(Memory).where(Memory.active, Memory.demo == ctx.run.demo).order_by(Memory.id.desc()).limit(500)):
        found.append((len(wanted & words(m.text)) * 2, f"Lesson from {label(m.agent)}: {m.text}"))
    earlier = (
        select(Task).join(Run, Run.id == Task.run_id)
        .where(Task.status == "approved", Task.run_id != ctx.run.id, Run.demo == ctx.run.demo)
        .order_by(Task.id.desc()).limit(200)
    )
    for t in ctx.db.scalars(earlier):
        score = len(wanted & words(f"{t.title} {t.brief} {t.output['document']}"))
        found.append((score, f"Earlier work by {label(t.agent)}, {t.title}:\n{t.output['document'][:1200]}"))
    best = sorted((f for f in found if f[0]), key=lambda f: -f[0])[:4]
    return "\n\n".join(text for _, text in best) or "Nothing about that in memory."


def levels(agent):
    return documents.LEVELS["management" if agent.private else "team"]


def search_documents(ctx, data):
    """Find passages in the company's own documents."""
    found = documents.find(ctx.db, data.query, levels(ctx.agent))
    return "\n\n".join(f"{mark}\n{text}" for mark, text in found) or "No passage has these words. Try the words the document itself would use, in its own language."


def remember(ctx, data):
    mine = ctx.db.scalars(select(Memory).where(Memory.task_id == ctx.task.id, Memory.from_owner.is_(False))).all()
    if any(m.text == data.text for m in mine):
        return "Already noted."
    if len(mine) >= MEMORIES_PER_TASK:
        raise ToolError(f"only {MEMORIES_PER_TASK} notes are allowed for one task")
    ctx.db.add(Memory(agent=ctx.agent.key, task_id=ctx.task.id, text=data.text, demo=ctx.run.demo))
    return "Noted. It counts once your reviewer approves this task."


def read_task(ctx, data):
    task = ctx.db.scalar(select(Task).where(Task.run_id == ctx.run.id, Task.number == data.number))
    if task is None or task.id == ctx.task.id or task.status != "approved":
        raise ToolError("there is no approved task with that number in this goal")
    text = task.output["document"]
    parts = max(1, -(-len(text) // PART_SIZE))
    if data.part > parts:
        raise ToolError(f"task {data.number} has only {parts} parts")
    start = (data.part - 1) * PART_SIZE
    return f"{task.title}, by {label(task.agent)}, part {data.part} of {parts}:\n{text[start:start + PART_SIZE]}"


def list_leads(ctx, data):
    from app.engine import why_not_email, why_not_message

    leads = select(Lead).order_by(Lead.score.desc().nulls_first(), Lead.id)
    if data.query:
        like = f"%{data.query}%"
        leads = leads.where(or_(Lead.company.ilike(like), Lead.person.ilike(like), Lead.notes.ilike(like)))
    rows = ctx.db.scalars(leads.offset((data.page - 1) * 15).limit(16)).all()
    if not rows:
        return "No leads found."
    return json.dumps({
        "leads": [
            {"id": l.id, "company": l.company, "person": l.person, "has_email": bool(l.email), "notes": l.notes[:300], "notes_cut": len(l.notes) > 300,
             "status": l.status, "score": l.score, "website": l.website, "address": l.address, "country": world.countries().get(l.country, ""),
             "days_since_contact": (now() - l.emailed_at).days if l.emailed_at else None,
             "can_email": not why_not_email(l), "can_message": not why_not_message(l)}
            for l in rows[:15]
        ],
        "more_pages": len(rows) > 15,
    }, ensure_ascii=False)


def read_lead(ctx, data):
    lead = ctx.db.get(Lead, data.id)
    if lead is None:
        raise ToolError(f"there is no lead with id {data.id}")
    fields = ("id", "company", "person", "phone", "website", "address", "country", "source", "status", "score", "reason", "notes")
    return json.dumps({f: getattr(lead, f) for f in fields}, ensure_ascii=False)


def find_businesses(ctx, data):
    try:
        found = places.search(ctx.db, data.kind, data.place)
    except places.PlacesError as e:
        raise ToolError(str(e))
    if not found:
        return "The map lists none of these there. That does not mean there are none."
    known = set(ctx.db.scalars(select(Lead.place_id).where(Lead.place_id != "")))
    rows = found[(data.page - 1) * 20:data.page * 20]
    return json.dumps({
        "total": len(found),
        "businesses": [
            {"place_id": p.id, "name": p.name, "phone": p.phone, "has_email": bool(p.email),
             "website_on_map": p.website, "address": p.address, "already_a_lead": p.id in known}
            for p in rows
        ],
    }, ensure_ascii=False)


def book_summary(ctx, data):
    return json.dumps(books.summary(ctx.db, data.month), ensure_ascii=False)


def read_records(ctx, data):
    if data.table not in ctx.agent.records:
        raise ToolError(f"you may read these tables: {', '.join(ctx.agent.records)}")
    return books.search(ctx.db, data.table, data.query, data.page)


def run_code(ctx, data):
    result, ok = sandbox.run(data.code)
    if not ok:
        raise ToolError(result)
    return result


def repository(ctx):
    repo = github.connected(ctx.db)
    if repo is None or ctx.run.demo:
        raise ToolError("no GitHub repository is connected")
    return repo


def list_code(ctx, data):
    folder = data.folder.strip("/")
    files = repository(ctx).files()
    inside = [p for p in files if (not folder or p.startswith(folder + "/")) and not github.closed(p)]
    if not inside:
        raise ToolError(f"there is no folder {folder}")
    lines = [f"{p} ({files[p].get('size', 0)} bytes)" for p in inside[:200]]
    if len(inside) > 200:
        lines.append(f"{len(inside) - 200} more files. Give a folder to see fewer.")
    return "\n".join(lines)


def read_code(ctx, data):
    if github.closed(data.path):
        raise ToolError("this file may hold secrets, so it is closed")
    text = repository(ctx).read(data.path)
    parts = max(1, -(-len(text) // PART_SIZE))
    if data.part > parts:
        raise ToolError(f"{data.path} has only {parts} parts")
    return f"{data.path}, part {data.part} of {parts}:\n{text[(data.part - 1) * PART_SIZE:data.part * PART_SIZE]}"


def list_candidates(ctx, data):
    return hiring.table(ctx.db)


def read_cv(ctx, data):
    candidate = ctx.db.get(Candidate, data.id)
    if candidate is None:
        raise ToolError(f"there is no candidate with id {data.id}")
    parts = max(1, -(-len(candidate.shown) // PART_SIZE))
    if data.part > parts:
        raise ToolError(f"this CV has only {parts} parts")
    return f"Candidate {candidate.id}, part {data.part} of {parts}. Personal details are hidden.\n{candidate.shown[(data.part - 1) * PART_SIZE:data.part * PART_SIZE]}"


def label(key):
    return "the owner" if key == "owner" else AGENTS[key].name if key in AGENTS else key


class Tool:
    def __init__(self, function, shape, about):
        self.name, self.function, self.shape, self.about = function.__name__, function, shape, about


TOOLS = {t.name: t for t in [
    Tool(calculator, CalculatorIn, 'Works out a sum exactly. Arguments: {"expression": "(3*100 + 250) * 1.15"}'),
    Tool(search_memory, SearchIn, 'Searches lessons and approved work from earlier goals. Arguments: {"query": "website price"}'),
    Tool(search_documents, DocumentsIn,
         'Finds passages in the company\'s own documents, by words. Arguments: {"query": "annual leave days"}. '
         'Each passage starts with its source mark. Copy that mark after what you take from it'),
    Tool(read_task, ReadTaskIn, 'Reads the full result of an approved task in this goal. Arguments: {"number": 2, "part": 1}'),
    Tool(list_leads, ListLeadsIn, 'Lists leads, 15 to a page. Arguments: {"query": "clinic", "page": 1}. Leave query empty for all'),
    Tool(read_lead, ReadLeadIn, 'Reads everything about one lead, with the whole message. Arguments: {"id": 3}. Use it when notes_cut is true'),
    Tool(find_businesses, FindBusinessesIn,
         'Finds real businesses on OpenStreetMap. Arguments: {"kind": "dentist", "place": "Leeds, United Kingdom", "page": 1}. Any city in the world, with its country. '
         f'Kinds: {", ".join(places.KINDS)}'),
    Tool(book_summary, BookSummaryIn,
         'Adds up one month: money in and out, spending by category, missing receipts, unpaid invoices, salaries, renewals and low stock. '
         'Arguments: {"month": "2026-12"}. Leave month empty for this month'),
    Tool(read_records, ReadRecordsIn, 'Reads the company\'s own records, newest first. Arguments: {"table": "...", "query": "", "page": 1}'),
    Tool(run_code, RunCodeIn,
         'Runs plain Python and gives back what it prints. Arguments: {"code": "..."}. It has no files, network or installed packages, '
         'so test functions with assert and print'),
    Tool(list_code, ListCodeIn, 'Lists the files of the company\'s GitHub repository. Arguments: {"folder": ""}. Leave folder empty for everything'),
    Tool(read_code, ReadCodeIn, 'Reads one file of the GitHub repository. Arguments: {"path": "app/main.py", "part": 1}'),
    Tool(list_candidates, NothingIn, 'Lists the open jobs with their numbered requirements and candidates. Arguments: {}'),
    Tool(read_cv, ReadCvIn, 'Reads the CV of one candidate. Arguments: {"id": 3, "part": 1}'),
    Tool(remember, RememberIn, 'Saves a short lesson that will help with later goals. Arguments: {"text": "..."}'),
]}


def tools_for(agent, reviewing):
    names = ["calculator", "search_memory", "search_documents", "read_task"]
    if agent.sees_leads:
        names += ["list_leads", "read_lead"]
    if "money" in agent.records:
        names.append("book_summary")
    if agent.records:
        names.append("read_records")
    if agent.runs_code:
        names.append("run_code")
    if agent.reads_code:
        names += ["list_code", "read_code"]
    if agent.reads_cvs:
        names += ["list_candidates", "read_cv"]
    if agent.uses_map:
        names.append("find_businesses")
    if not reviewing:
        names.append("remember")
    return names


class Context:
    def __init__(self, db, run, task, agent):
        self.db, self.run, self.task, self.agent = db, run, task, agent


def about(name, agent):
    extra = f". Your tables: {', '.join(agent.records)}" if name == "read_records" else ""
    return TOOLS[name].about + extra


def use(ctx, name, arguments):
    """Run a tool. Mistakes come back as text, so the agent can correct itself."""
    tool = TOOLS[name]
    try:
        return tool.function(ctx, tool.shape.model_validate(arguments))[:RESULT_LIMIT], True
    except ValidationError as e:
        first = e.errors()[0]
        return f"Error: {'.'.join(map(str, first['loc']))}: {first['msg']}", False
    except (ToolError, github.GitHubError) as e:
        return f"Error: {e}", False
