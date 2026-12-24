"""Talks to AI services. Most of them copy the OpenAI format, so one class serves them all."""

import httpx

from app import config

PRESETS = [
    {"id": "gemini", "name": "Google Gemini", "kind": "gemini", "url": "https://generativelanguage.googleapis.com/v1beta"},
    {"id": "groq", "name": "Groq", "kind": "openai", "url": "https://api.groq.com/openai/v1"},
    {"id": "openrouter", "name": "OpenRouter", "kind": "openai", "url": "https://openrouter.ai/api/v1"},
    {"id": "openai", "name": "OpenAI", "kind": "openai", "url": "https://api.openai.com/v1"},
    {"id": "anthropic", "name": "Anthropic Claude", "kind": "anthropic", "url": "https://api.anthropic.com/v1"},
    {"id": "deepseek", "name": "DeepSeek", "kind": "openai", "url": "https://api.deepseek.com/v1"},
    {"id": "mistral", "name": "Mistral", "kind": "openai", "url": "https://api.mistral.ai/v1"},
    {"id": "cerebras", "name": "Cerebras", "kind": "openai", "url": "https://api.cerebras.ai/v1"},
    {"id": "together", "name": "Together AI", "kind": "openai", "url": "https://api.together.xyz/v1"},
    {"id": "ollama", "name": "Ollama on this computer", "kind": "openai", "url": "http://localhost:11434/v1"},
    {"id": "other", "name": "Any other OpenAI compatible API", "kind": "openai", "url": ""},
]


class Answer(str):
    """The text of an answer, together with how many tokens it took."""

    tokens_in = tokens_out = 0

    @classmethod
    def of(cls, text, tokens_in, tokens_out):
        answer = cls(text or "")
        answer.tokens_in, answer.tokens_out = tokens_in or 0, tokens_out or 0
        return answer


class OpenAICompatible:
    price_in = price_out = 0.0

    def __init__(self, client, name, url, key, model):
        self.client, self.name, self.url, self.key, self.model = client, name, url.rstrip("/"), key, model
        self.json_mode = True

    def headers(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def complete(self, system, prompt):
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        response = self.client.post(f"{self.url}/chat/completions", headers=self.headers(), json=body)
        if self.json_mode and response.status_code in (400, 422):
            # Some models do not know JSON mode. The prompt asks for JSON as well.
            self.json_mode = False
            return self.complete(system, prompt)
        response.raise_for_status()
        data = response.json()
        used = data.get("usage") or {}
        return Answer.of(data["choices"][0]["message"]["content"], used.get("prompt_tokens"), used.get("completion_tokens"))

    def models(self):
        response = self.client.get(f"{self.url}/models", headers=self.headers())
        response.raise_for_status()
        data = response.json()
        return [m["id"] for m in (data["data"] if isinstance(data, dict) else data)]


class Anthropic(OpenAICompatible):
    def headers(self):
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01"}

    def complete(self, system, prompt):
        response = self.client.post(f"{self.url}/messages", headers=self.headers(), json={
            "model": self.model, "max_tokens": 8000, "system": system, "messages": [{"role": "user", "content": prompt}],
        })
        response.raise_for_status()
        data = response.json()
        used = data.get("usage") or {}
        return Answer.of("".join(part.get("text", "") for part in data["content"]), used.get("input_tokens"), used.get("output_tokens"))

    def models(self):
        response = self.client.get(f"{self.url}/models", headers=self.headers(), params={"limit": 200})
        response.raise_for_status()
        return [m["id"] for m in response.json()["data"]]


class Gemini(OpenAICompatible):
    def headers(self):
        return {"x-goog-api-key": self.key}

    def complete(self, system, prompt):
        response = self.client.post(f"{self.url}/models/{self.model}:generateContent", headers=self.headers(), json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        })
        response.raise_for_status()
        data = response.json()
        used = data.get("usageMetadata") or {}
        parts = data["candidates"][0]["content"]["parts"]
        # Thinking is billed as output too.
        out = (used.get("candidatesTokenCount") or 0) + (used.get("thoughtsTokenCount") or 0)
        return Answer.of("".join(p.get("text", "") for p in parts if not p.get("thought")), used.get("promptTokenCount"), out)

    def models(self):
        response = self.client.get(f"{self.url}/models", headers=self.headers(), params={"pageSize": 200})
        response.raise_for_status()
        return [m["name"].removeprefix("models/") for m in response.json()["models"]
                if "generateContent" in m.get("supportedGenerationMethods", [])]


KINDS = {"openai": OpenAICompatible, "anthropic": Anthropic, "gemini": Gemini}


def connect(kind, name, url, key, model="", price_in=0.0, price_out=0.0):
    found = KINDS[kind](httpx.Client(timeout=config.LLM_TIMEOUT), name, url, key, model)
    found.price_in, found.price_out = price_in, price_out
    return found


def from_env():
    """Keys in .env still work. OPENAI_COMPATIBLE_* fits any other service."""
    urls = {p["id"]: p for p in PRESETS}
    found = []
    if config.GEMINI_API_KEY:
        found.append(connect("gemini", "Gemini", urls["gemini"]["url"], config.GEMINI_API_KEY, config.GEMINI_MODEL))
    if config.GROQ_API_KEY:
        found.append(connect("openai", "Groq", urls["groq"]["url"], config.GROQ_API_KEY, config.GROQ_MODEL))
    if config.AI_URL and config.AI_MODEL:
        found.append(connect("openai", "Your API", config.AI_URL, config.AI_KEY, config.AI_MODEL))
    return found


def explain(error):
    """Say what went wrong in words the owner can act on."""
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return {
            401: "The key was refused. Check it and paste it again.",
            403: "This key may not use this model or service.",
            404: "The address or the model name was not found.",
            402: "The account has no credit left.",
            429: "The limit of this key is used up for now.",
        }.get(code, f"The service answered with error {code}.")
    if isinstance(error, httpx.TimeoutException):
        return "The service took too long to answer."
    if isinstance(error, (httpx.HTTPError, httpx.InvalidURL)):
        return "The service could not be reached. Check the address."
    return "The service answered in a way this app does not understand."
