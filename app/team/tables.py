"""Checks the arithmetic in Markdown tables, so a wrong sum never depends on a reviewer noticing it."""

import re
from decimal import Decimal

TOTAL = re.compile(r"^(grand |net )?total( (cost|price|amount|due|sum|taka|to pay|\(.*\)))?:?$|^(সর্ব)?মোট( (খরচ|টাকা|দাম))?:?$", re.I)
SUBTOTAL = re.compile(r"^sub-? ?total:?$", re.I)
# Rows that are taken away, and columns that nobody adds up.
TAKEN_AWAY = re.compile(r"discount|less\b|minus|paid|advance|deduct|refund|ছাড়|ছাড়", re.I)
NOT_ADDED = re.compile(r"rate|price|each|unit|average|avg|per\b|%|score|date|no\.|দর|হার", re.I)


def number(cell):
    """The number in a table cell, None for an empty cell, and a ValueError for words."""
    text = "".join(str(int(c)) if c.isdecimal() else c for c in cell)
    text = re.sub(r"taka|tk\.?|bdt|৳|টাকা|[*_`,\s]", "", text, flags=re.I)
    if text in ("", "-", "–", "—"):
        return None
    if not re.fullmatch(r"-?\d+(\.\d+)?", text):
        raise ValueError(cell)
    return Decimal(text)


def tables(document):
    rows = []
    for line in [*document.splitlines(), ""]:
        if line.strip().startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif rows:
            yield rows
            rows = []


def show(value):
    return f"{value.normalize():f}"


def wrong_total(document):
    """Describe the first total that does not add up, or return an empty string."""
    for header, *rows in tables(document):
        rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
        problem = wrong_line(header, rows)
        if problem:
            return problem
        for column in range(1, len(header)):
            if NOT_ADDED.search(header[column]):
                continue
            problem = check_column(header[column], [(re.sub(r"[*_`]", "", r[0]).strip(), r[column]) for r in rows if len(r) > column])
            if problem:
                return problem
    return ""


def wrong_line(header, rows):
    """Check quantity x price = amount on every line that has all three."""
    def column(pattern):
        found = [i for i, name in enumerate(header) if i and re.search(pattern, name, re.I)]
        return found[0] if len(found) == 1 else None

    quantity = column(r"^(qty|quantity|days|hours|units|months|pieces|পরিমাণ)$")
    price = column(r"each|unit price|^rate|per (day|hour|unit|month|piece)|দর")
    amount = column(r"^(line )?(amount|cost|total|sum)( \(.*\))?$|^মোট$")
    if None in (quantity, price, amount):
        return ""
    for r in rows:
        try:
            q, p, a = (number(r[i]) for i in (quantity, price, amount))
        except (ValueError, IndexError):
            continue
        if None not in (q, p, a) and abs(q * p - a) > Decimal("0.5"):
            return f'the line "{r[0]}" is wrong: {show(q)} x {show(p)} is {show(q * p)}, not {show(a)}'
    return ""


def check_column(name, cells):
    items = []
    for label, cell in cells:
        if TAKEN_AWAY.search(label):
            return ""
        try:
            value = number(cell)
        except ValueError:
            return ""
        if value is None:
            continue
        subtotal = SUBTOTAL.search(label)
        if (subtotal or TOTAL.search(label)) and len(items) > 1:
            places = max(-v.as_tuple().exponent for v in items)
            allowed = Decimal(len(items)) / 2 / 10 ** places if places > 0 else 0
            if abs(sum(items) - value) > allowed:
                return f'the column "{name}" does not add up: the rows give {show(sum(items))} but {label} says {show(value)}'
            if not subtotal:
                return ""
            items = [value]
        else:
            items.append(value)
    return ""
