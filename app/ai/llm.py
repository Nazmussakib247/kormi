import json
import logging
import re
import threading
import time

import httpx
from pydantic import ValidationError
from sqlalchemy import select

from app import config
from app.ai import providers
from app.ai.keys import unlock
from app.db import AIProvider

log = logging.getLogger("kormi.llm")


class LLMError(Exception):
    """No answer. temporary is true when the service failed, and false when the model kept answering badly."""

    def __init__(self, message, temporary=False):
        super().__init__(message)
        self.temporary = temporary


def parse_json(text):
    text = re.sub(r"^\s*```(?:json)?|```\s*$", "", text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        # Some models write a sentence before or after the JSON.
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise
        return json.loads(text[start:end + 1])


class LLM:
    """Asks a model for JSON in a given shape.

    When more than one provider is set up, workers and reviewers use different
    ones, so the work is not marked by the model that wrote it.
    """

    demo = False

    def __init__(self, fixed=None, pause=None, sleep=time.sleep, sessions=None):
        self.fixed = fixed
        self.sessions = sessions
        self.pause = config.LLM_PAUSE if pause is None else pause
        self.sleep = sleep
        self.last_call = 0.0
        self.waiting = threading.Lock()
        self.saved, self.saved_version = [], None
        # What the last question of each thread took, one entry for every try.
        self.local = threading.local()

    @property
    def providers(self):
        return [p for p, _ in self.roles()]

    def roles(self):
        """Every usable provider with its role, in the owner's order. Those from .env come last."""
        if self.fixed is not None:
            return [(p, "both") for p in self.fixed]
        if self.sessions:
            with self.sessions() as db:
                rows = db.scalars(select(AIProvider).where(AIProvider.active).order_by(AIProvider.position, AIProvider.id)).all()
            version = [(r.id, r.changed_at) for r in rows]
            if version != self.saved_version:
                self.saved = [
                    (providers.connect(r.kind, r.name, r.url, unlock(r.key), r.model, r.price_in, r.price_out), r.role)
                    for r in rows if unlock(r.key) or not r.key
                ]
                self.saved_version = version
        if not hasattr(self, "env"):
            self.env = [(p, "both") for p in providers.from_env()]
        return self.saved + self.env

    def order(self, role):
        found = self.roles()
        chosen = [p for p, r in found if r == role]
        shared = [p for p, r in found if r == "both"]
        rest = [p for p, r in found if r not in (role, "both")]
        if role == "reviewer":
            shared.reverse()
        return chosen + shared + rest

    @property
    def calls(self):
        return getattr(self.local, "calls", [])

    def complete(self, provider, system, prompt):
        started = time.monotonic()
        call = {"provider": provider.name, "model": getattr(provider, "model", ""), "ok": False, "tokens_in": 0, "tokens_out": 0, "cost": 0.0, "seconds": 0.0}
        self.local.calls.append(call)
        try:
            text = provider.complete(system, prompt)
            call["tokens_in"], call["tokens_out"] = getattr(text, "tokens_in", 0), getattr(text, "tokens_out", 0)
            call["cost"] = (call["tokens_in"] * getattr(provider, "price_in", 0) + call["tokens_out"] * getattr(provider, "price_out", 0)) / 1_000_000
            return text, call
        finally:
            call["seconds"] = time.monotonic() - started

    takes_schema = True

    def ask(self, role, system, prompt, shape, check=None, schema=None):
        self.local.calls = []
        schema = json.dumps(schema or shape.model_json_schema(), ensure_ascii=False)
        system = f"{system}\n\nReply with one JSON object only, matching this schema:\n{schema}"

        last, temporary = "no AI provider is set up", True
        for provider in self.order(role):
            extra = ""
            for attempt in range(3):
                try:
                    self.wait()
                    text, call = self.complete(provider, system, prompt + extra)
                    result = shape.model_validate(parse_json(text))
                    problem = check(result) if check else None
                    if problem:
                        raise ValueError(problem)
                    call["ok"] = True
                    return result
                except httpx.HTTPStatusError as e:
                    code = e.response.status_code
                    last, temporary = f"{provider.name}: {providers.explain(e)}", True
                    log.warning("%s answered with HTTP %s", provider.name, code)
                    if code != 429 and code < 500:
                        break
                    self.sleep(5 * (attempt + 1))
                except (httpx.HTTPError, httpx.InvalidURL) as e:
                    last, temporary = f"{provider.name}: {providers.explain(e)}", True
                    log.warning("%s failed: %s", provider.name, type(e).__name__)
                    self.sleep(3 * (attempt + 1))
                except (ValidationError, ValueError, KeyError, IndexError, TypeError) as e:
                    last, temporary = f"{provider.name} gave an answer that could not be used: {str(e)[:300]}", False
                    log.warning("%s gave an unusable answer", provider.name)
                    extra = f"\n\nYour previous answer was rejected: {str(e)[:600]}\nFix that and answer again."
        raise LLMError(last, temporary)

    def wait(self):
        with self.waiting:
            left = self.pause - (time.monotonic() - self.last_call)
            if left > 0:
                self.sleep(left)
            self.last_call = time.monotonic()


class Brain:
    """The real models when there are any, and the canned demo answers when there are none."""

    def __init__(self, real, demo):
        self.real, self.canned = real, demo

    @property
    def demo(self):
        return not self.real.providers

    def now(self):
        return self.canned if self.demo else self.real

    def for_run(self, run):
        # A goal that started as a demo ends as one, so canned and real work never mix.
        return self.canned if run.demo else self.real
