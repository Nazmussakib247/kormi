"""The company's own documents: reading files, cutting them into passages and finding the right ones."""

import json
import math
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select

from app.db import Document, Passage

KINDS = ("pdf", "docx", "txt", "md")
MAX_BYTES = 15_000_000
MAX_PASSAGES = 5000
PASSAGE = 1200
# Who may use a document. Customers only ever hear from the public ones.
LEVELS = {"public": ("public",), "team": ("public", "team"), "management": ("public", "team", "management")}
MARK = re.compile(r"\[([^\[\]\n]{1,100}), (page|part) (\d{1,4})\]")
COMMON = set(
    "the a an and or of to in on at for from by with is are was were be been it its this that these those as if not no do does did how what when "
    "who which where why can could may will would shall should must have has had we our you your they their there than then so about into per any all "
    "এবং ও আর বা কি কী কে কেন কত কবে কোন কোথায় কিভাবে কীভাবে এই সেই যে যা তা এটা এটি থেকে জন্য জন্যে সঙ্গে সাথে হয় হবে হলে করা করে করতে আছে না".split()
)


class FileProblem(Exception):
    """A message for the person who sent the file."""


def kind_of(name):
    kind = Path(name).suffix.lower().lstrip(".")
    if kind not in KINDS:
        raise FileProblem("Send a PDF, Word (.docx), text or Markdown file.")
    return kind


def read_file(name, data):
    """The text of a file as a list of pages. Only a PDF has real pages."""
    kind = kind_of(name)
    if not data:
        raise FileProblem("This file is empty.")
    if len(data) > MAX_BYTES:
        raise FileProblem(f"This file is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        done = subprocess.run([sys.executable, "-P", str(Path(__file__).with_name("extract.py")), kind], input=data, capture_output=True, timeout=60)
        answer = json.loads(done.stdout)
    except (subprocess.TimeoutExpired, ValueError):
        raise FileProblem("This file could not be read. It may be damaged.")
    if "problem" in answer:
        raise FileProblem(answer["problem"])
    return [unicodedata.normalize("NFC", p) for p in answer["pages"]]


def cut(text, size=PASSAGE):
    """Cut a text into passages, between paragraphs where possible and otherwise between sentences."""
    passages, current = [], ""
    for paragraph in re.split(r"\n\s*\n|\n", text):
        paragraph = paragraph.strip()
        while paragraph:
            piece = paragraph
            if len(piece) > size:
                ends = [m.end() for m in re.finditer(r"[.!?।]\s", piece[:size])] or [piece.rfind(" ", 0, size)]
                piece = piece[:ends[-1] if ends[-1] > size // 3 else size]
            if current and len(current) + len(piece) > size:
                passages.append(current)
                current = ""
            current = f"{current}\n{piece.strip()}" if current else piece.strip()
            paragraph = paragraph[len(piece):].strip()
    return passages + [current] if current else passages


def tidy_name(name):
    """The name is part of the source mark, so it may not hold brackets."""
    return re.sub(r"\s+", " ", re.sub(r"[\[\]\x00-\x1f]", " ", Path(name).stem)).strip()[:80] or "Document"


def add(db, filename, data, level="team"):
    pages = read_file(filename, data)
    return save(db, tidy_name(filename), kind_of(filename), pages, level)


def add_text(db, name, text, level="team"):
    return save(db, name, "txt", [text], level)


def save(db, base, kind, pages, level):
    name, number = base, 2
    while db.scalar(select(Document.id).where(func.lower(Document.name) == name.lower())):
        name, number = f"{base} {number}", number + 1
    if kind == "pdf":
        passages = [(number, piece) for number, page in enumerate(pages, 1) for piece in cut(page)]
    else:
        passages = list(enumerate(cut(pages[0]), 1))
    if (db.scalar(select(func.count()).select_from(Passage)) or 0) + len(passages) > MAX_PASSAGES:
        raise FileProblem("There is no room for more documents. Delete one you no longer need.")
    document = Document(name=name, kind=kind, pages=len(pages) if kind == "pdf" else len(passages), level=level)
    db.add(document)
    db.flush()
    db.add_all([Passage(document_id=document.id, page=page, text=text) for page, text in passages])
    return document


def mark(document, page):
    return f"[{document.name}, {'page' if document.kind == 'pdf' else 'part'} {page}]"


def tokens(text):
    text = unicodedata.normalize("NFC", text).lower()
    return [w for w in re.split(r"[\s.,;:!?()\[\]{}\"'“”‘’।|*#`/\\_–—-]+", text) if (len(w) > 1 or w.isdecimal()) and w not in COMMON]


def related(a, b):
    """Leave and leaves, ছুটি and ছুটির. Endings change, the start of a word stays."""
    if a == b:
        return 1.0
    short, long = sorted((a, b), key=len)
    if len(short) < 3 or short.isdecimal() or long.isdecimal():
        return 0.0
    same = next((i for i, (x, y) in enumerate(zip(short, long)) if x != y), len(short))
    return 0.6 if same >= 3 and same >= 0.6 * len(long) else 0.0


def visible(db, levels):
    return db.scalars(select(Document).where(Document.level.in_(levels)).order_by(Document.name)).all()


def fit(texts, query, most=20):
    """How well each text fits the words of the query (BM25). Works the same for Bangla and English."""
    scores = [0.0] * len(texts)
    counted = [Counter(tokens(t)) for t in texts]
    lengths = [sum(c.values()) or 1 for c in counted]
    average = sum(lengths) / (len(lengths) or 1)
    vocabulary = set().union(*counted)
    for word in list(dict.fromkeys(tokens(query)))[:most]:
        close = {v: r for v in vocabulary if (r := related(word, v))}
        amounts = [sum(c[v] * r for v, r in close.items() if v in c) if len(close) < len(c) else sum(n * close[v] for v, n in c.items() if v in close) for c in counted]
        have = sum(a > 0 for a in amounts)
        weight = math.log(1 + (len(texts) - have + 0.5) / (have + 0.5))
        for i, amount in enumerate(amounts):
            scores[i] += weight * amount * 2.2 / (amount + 1.2 * (0.25 + 0.75 * lengths[i] / average))
    return scores


def find(db, query, levels, limit=5):
    """The passages that fit the words best."""
    documents = {d.id: d for d in visible(db, levels)}
    if not documents or not tokens(query):
        return []
    rows = db.execute(select(Passage.document_id, Passage.page, Passage.text).where(Passage.document_id.in_(documents)).order_by(Passage.id)).all()
    # The name of a document says what it is about, so it counts as part of each passage.
    scores = fit([f"{documents[r.document_id].name} {r.text}" for r in rows], query)
    best = sorted((i for i in range(len(rows)) if scores[i] > 0), key=lambda i: -scores[i])[:limit]
    return [(mark(documents[rows[i].document_id], rows[i].page), rows[i].text) for i in best]


def unknown_mark(text, seen):
    """The first source mark in the text that was never shown to the writer."""
    known = {m.group().lower() for m in MARK.finditer(seen)}
    return next((m.group() for m in MARK.finditer(text) if m.group().lower() not in known), None)
