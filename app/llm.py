import json
import logging
import re
import time

import httpx
from pydantic import ValidationError

from app import config

log = logging.getLogger("kormi.llm")


class LLMError(Exception):
    """No answer. temporary is true when the service failed, and false when the model kept answering badly."""

    def __init__(self, message, temporary=False):
        super().__init__(message)
        self.temporary = temporary


def parse_json(text):
    text = re.sub(r"^\s*```(?:json)?|```\s*$", "", text or "").strip()
    return json.loads(text)


class Gemini:
    name = "gemini"

    def __init__(self, client):
        self.client = client

    def complete(self, system, prompt):
        response = self.client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent",
            headers={"x-goog-api-key": config.GEMINI_API_KEY},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
            },
        )
        response.raise_for_status()
        parts = response.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))


class Groq:
    name = "groq"

    def __init__(self, client):
        self.client = client

    def complete(self, system, prompt):
        response = self.client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
            json={
                "model": config.GROQ_MODEL,
                "temperature": 0.4,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


class LLM:
    """Asks a model for JSON in a given shape.

    When two providers are set up, workers use the first and reviewers use the
    second, so the work is not marked by the model that wrote it.
    """

    demo = False

    def __init__(self, providers=None, pause=None, sleep=time.sleep):
        client = httpx.Client(timeout=config.LLM_TIMEOUT)
        if providers is None:
            providers = []
            if config.GEMINI_API_KEY:
                providers.append(Gemini(client))
            if config.GROQ_API_KEY:
                providers.append(Groq(client))
        self.providers = providers
        self.pause = config.LLM_PAUSE if pause is None else pause
        self.sleep = sleep
        self.last_call = 0.0

    def ask(self, role, system, prompt, shape, check=None):
        order = list(self.providers)
        if role == "reviewer":
            order.reverse()
        schema = json.dumps(shape.model_json_schema(), ensure_ascii=False)
        system = f"{system}\n\nReply with one JSON object only, matching this schema:\n{schema}"

        last, temporary = "no AI provider is set up", True
        for provider in order:
            extra = ""
            for attempt in range(3):
                try:
                    self.wait()
                    result = shape.model_validate(parse_json(provider.complete(system, prompt + extra)))
                    problem = check(result) if check else None
                    if problem:
                        raise ValueError(problem)
                    return result
                except httpx.HTTPStatusError as e:
                    code = e.response.status_code
                    last, temporary = f"{provider.name} answered with HTTP {code}", True
                    log.warning(last)
                    if code != 429 and code < 500:
                        break
                    self.sleep(5 * (attempt + 1))
                except httpx.HTTPError as e:
                    last, temporary = f"{provider.name} could not be reached ({type(e).__name__})", True
                    log.warning(last)
                    self.sleep(3 * (attempt + 1))
                except (ValidationError, ValueError, KeyError, IndexError, TypeError) as e:
                    last, temporary = f"{provider.name} gave an answer that could not be used: {str(e)[:300]}", False
                    log.warning(last)
                    extra = f"\n\nYour previous answer was rejected: {str(e)[:600]}\nFix that and answer again."
        raise LLMError(last, temporary)

    def wait(self):
        left = self.pause - (time.monotonic() - self.last_call)
        if left > 0:
            self.sleep(left)
        self.last_call = time.monotonic()
