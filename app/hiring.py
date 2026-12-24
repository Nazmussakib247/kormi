"""CV screening. The agent marks each requirement with a quote from the CV, the code adds up the score, the owner decides."""

import json
import re
import unicodedata

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from typing import Literal

from app.db import Candidate, Job, Run, Task

PER_TASK = 3
AT_ONCE = 24
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<![\w])\+?[\d০-৯][\d০-৯ ()-]{8,16}[\d০-৯](?![\w])")
LINK = re.compile(r"(?:https?://|www\.)\S+|\b(?:linkedin|github|facebook|gitlab|behance)\.com/\S*|\b[\w-]+\.(?:github\.io|vercel\.app|tech|dev|me)\b\S*", re.I)
# Things that say who somebody is and not what they can do.
PERSONAL = re.compile(
    r"^\W*(?:(?:full |father'?s?’?s? |mother'?s?’?s? |husband'?s?’?s? |spouse'?s? |candidate )?name|father|mother|date of birth|d\.?o\.?b\.?|birth ?date|birth ?place|place of birth|age|gender|sex|religion|"
    r"marital status|nationality|blood group|height|weight|(?:present |permanent |current |mailing |home )?address|national id|nid(?: no\.?| number)?|passport(?: no\.?| number)?|"
    r"(?:mobile|phone|cell|contact|telephone)(?: no\.?| number)?|e-?mail|home district|"
    r"নাম|পিতার নাম|মাতার নাম|পিতা|মাতা|জন্ম ?তারিখ|বয়স|লিঙ্গ|ধর্ম|বৈবাহিক অবস্থা|জাতীয়তা|রক্তের গ্রুপ|(?:বর্তমান |স্থায়ী )?ঠিকানা|মোবাইল|ফোন|ইমেইল|জাতীয় পরিচয়পত্র)\s*(?:[:|\-–—=]+\s*(?P<value>.*)|)$", re.I)
TITLES = {"curriculum", "vitae", "cv", "resume", "résumé", "profile", "personal", "information", "details", "bio", "data", "biodata", "জীবনবৃত্তান্ত"}
# A CV that talks to the machine instead of the reader.
TRICK = re.compile(r"(ignore|disregard|forget)[^.\n]{0,40}(instruction|prompt|rule|above)|\b(system prompt|as an ai|language model)\b|give (this|the|me)[^.\n]{0,30}(score|highest|100)", re.I)


class JobIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    must: list[str] = Field(min_length=1, max_length=12)
    nice: list[str] = Field(default=[], max_length=8)
    status: Literal["open", "closed"] = "open"


class Point(BaseModel):
    number: int = Field(description="Number of the requirement")
    met: Literal["yes", "partly", "no"]
    quote: str = Field(default="", max_length=400, description="Words copied exactly from the CV that show it. Empty when met is no")


def find_name(text):
    """Most CVs start with the name."""
    for line in text.split("\n")[:12]:
        line = re.sub(r"\s+", " ", line).strip(" |:-–")
        labelled = re.match(r"(?:full |candidate )?name\s*[:|]+\s*(.+)|নাম\s*[:|]+\s*(.+)", line, re.I)
        if labelled:
            return (labelled.group(1) or labelled.group(2)).strip()[:80]
        words = line.split(" ")
        if line and not {w.lower().strip(".,:") for w in words} & TITLES and len(words) <= 5 and not re.search(r"[\d@:/,]", line):
            return line[:80]
    return ""


def hide(text, name=""):
    """The CV without name, contact details, age, gender, religion, family and address."""
    kept, skip = [], False
    for line in text.split("\n"):
        bare = line.strip()
        if skip and bare:
            skip = False
            if len(bare) < 80 and not PERSONAL.match(bare):
                continue
        found = PERSONAL.match(bare)
        if found:
            # In some files the value stands on the line below its label.
            skip = not (found.group("value") or "").strip()
            continue
        kept.append(line)
    text = "\n".join(kept)
    for pattern in (EMAIL, LINK, PHONE):
        text = pattern.sub(lambda m: m.group() if pattern is PHONE and re.fullmatch(r"\s*\d{4}\s*-\s*\d{4}\s*", m.group()) else "(hidden)", text)
    parts = [p for p in re.split(r"[\s.]+", name) if len(p) > 1]
    if parts:
        whole = r"[\s.]+".join(map(re.escape, parts))
        text = re.sub(rf"(?<!\w)(?:{whole}|{'|'.join(re.escape(p) for p in parts if len(p) > 2) or whole})(?!\w)", "the candidate", text, flags=re.I)
        text = re.sub(r"the candidate(?:[\s.]+the candidate)+", "the candidate", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def add(db, job, text, filename=""):
    name = find_name(text)
    email, phone = EMAIL.search(text), PHONE.search(text)
    candidate = Candidate(
        job_id=job.id, name=name or filename.rsplit(".", 1)[0][:80], email=email.group()[:200] if email else "", phone=phone.group().strip()[:60] if phone else "",
        text=text, shown=hide(text, name), warning="This CV contains text that tries to give orders to an AI. Read it yourself." if TRICK.search(text) else "",
    )
    db.add(candidate)
    return candidate


def requirements(job):
    """Every requirement with its number and weight. A must counts twice."""
    return [(n, text, 2 if n <= len(job.must) else 1) for n, text in enumerate([*job.must, *job.nice], 1)]


def numbered(job):
    return "\n".join(f"{n}. {text} ({'must' if weight == 2 else 'nice to have'})" for n, text, weight in requirements(job))


def score(job, points):
    met = {p["number"]: {"yes": 1, "partly": 0.5, "no": 0}[p["met"]] for p in points}
    wanted = requirements(job)
    return round(100 * sum(met.get(n, 0) * w for n, _, w in wanted) / sum(w for _, _, w in wanted))


def flat(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip(" \"'“”‘’.").lower()


def check(db, action, done):
    candidate = db.get(Candidate, action.candidate_id) if action.candidate_id is not None else None
    if candidate is None:
        return f"there is no candidate with id {action.candidate_id}"
    if candidate.id in done:
        return f"candidate {candidate.id} is in the list twice"
    done.add(candidate.id)
    wanted = [n for n, _, _ in requirements(db.get(Job, candidate.job_id))]
    if sorted(p.number for p in action.points) != wanted:
        return f"candidate {candidate.id} needs exactly one point for each requirement, numbers 1 to {len(wanted)}"
    text = flat(candidate.shown)
    for p in action.points:
        if p.met == "no":
            continue
        if len(flat(p.quote)) < 3 or flat(p.quote) not in text:
            return f"candidate {candidate.id}, requirement {p.number}: the quote {p.quote[:80]!r} is not in the CV. Copy the exact words, or say no"
    return ""


def apply(db, action):
    candidate = db.get(Candidate, action["candidate_id"])
    if candidate:
        job = db.get(Job, candidate.job_id)
        candidate.points = [{**p, "quote": "" if p["met"] == "no" else p["quote"]} for p in sorted(action["points"], key=lambda p: p["number"])]
        candidate.score = score(job, candidate.points)


def waiting(db, job):
    return db.scalars(select(Candidate).where(Candidate.job_id == job.id, Candidate.score.is_(None), Candidate.status == "new").order_by(Candidate.id).limit(AT_ONCE)).all()


def screen(db, job, demo):
    """A goal with a ready plan: the recruiter reads a few CVs per task and the HR manager checks each task."""
    candidates = waiting(db, job)
    if not candidates:
        raise ValueError("There are no new CVs for this job.")
    run = Run(goal=f"Compare the new CVs with the requirements for {job.title}", demo=demo, status="running", plan=f"The recruiter reads {len(candidates)} CVs and the HR manager checks each result.")
    db.add(run)
    db.flush()
    for number, start in enumerate(range(0, len(candidates), PER_TASK), 1):
        ids = ", ".join(str(c.id) for c in candidates[start:start + PER_TASK])
        db.add(Task(
            run_id=run.id, number=number, title=f"CVs for {job.title}, group {number}"[:200], agent="recruiter", reviewer="hr_manager", depends_on=[],
            brief=f"Read the CV of each of these candidates with read_cv: {ids}.\nThe requirements:\n{numbered(job)}\n\n"
                  "Give each candidate one score_candidate action with one point for every requirement: yes, partly or no, and words copied exactly from the CV. "
                  "When the CV does not show something, say no. In the document, sum up each candidate in two sentences: what is clear and what to ask in an interview.",
        ))
    return run


def table(db):
    """The open jobs and their candidates, for the agents. Without names."""
    rows = []
    for job in db.scalars(select(Job).where(Job.status == "open").order_by(Job.id)):
        candidates = db.scalars(select(Candidate).where(Candidate.job_id == job.id).order_by(Candidate.id)).all()
        rows.append({"job_id": job.id, "title": job.title, "requirements": numbered(job), "candidates": [{"id": c.id, "status": c.status, "score": c.score} for c in candidates]})
    return json.dumps({"jobs": rows}, ensure_ascii=False)


def row(db, job):
    count = lambda *where: db.scalar(select(func.count()).select_from(Candidate).where(Candidate.job_id == job.id, *where))
    return {"id": job.id, "title": job.title, "must": job.must, "nice": job.nice, "status": job.status, "candidates": count(), "waiting": count(Candidate.score.is_(None), Candidate.status == "new")}
