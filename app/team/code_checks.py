"""Finds broken Python and leaked secrets in what the agents write. The code is read, never run."""

import ast
import re
import textwrap

FENCE = re.compile(r"^[ \t]*```(\w*)[^\n]*\n(.*?)^[ \t]*```", re.S | re.M)
KEY_SHAPES = re.compile(
    r"\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
ASSIGNED = re.compile(r"(\w*(?:password|passwd|secret|token|api_?key)\w*)[\"']?\s*[:=]\s*[\"']([^\"'\s]{10,})[\"']", re.I)
EXAMPLE = re.compile(r"your|example|change|placeholder|replace|dummy|test|xxx|\*\*|<|\$|\{|env", re.I)


def python_blocks(document):
    for language, code in FENCE.findall(document):
        if language.lower() in ("python", "py", "python3") and ">>>" not in code:
            yield textwrap.dedent(code)


def broken_python(document):
    for code in python_blocks(document):
        try:
            ast.parse(code)
        except (SyntaxError, ValueError) as e:
            return f"the Python code does not run: {e.__class__.__name__}: {e}"
    return ""


def leaked_secret(document):
    if KEY_SHAPES.search(document):
        return "the document contains what looks like a real secret key. Read keys from the environment"
    for name, value in ASSIGNED.findall(document):
        if not EXAMPLE.search(value):
            return f"the document gives {name} a value that looks like a real secret. Read it from the environment"
    return ""
