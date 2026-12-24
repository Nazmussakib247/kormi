import httpx
import pytest
from sqlalchemy import select

from app import config
from app.ai.keys import lock
from app.ai.llm import LLM
from app.ai.providers import Answer, connect
from app.db import AIProvider, Company, Run, Usage, make_session_factory
from app.team.engine import Engine
from app.team.results import results
from tests.test_engine import BAD, GOOD, REPORT, FakeLLM, load, plan, start, work


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/s.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT", services="Websites"))
        db.commit()
    return factory


def test_quality_is_counted_from_the_reviews(sessions):
    start(sessions, plan(("content_writer", []), ("content_writer", []), ("coo", [])), work(), BAD, work(), GOOD, work(), GOOD, work(), GOOD, REPORT)
    with sessions() as db:
        r = results(db, demo=False)
        writer = next(a for a in r["agents"] if a["agent"] == "content_writer")
        assert (writer["files"], writer["approved"], writer["sent_back"], writer["first_time"], writer["first_score"]) == (2, 2, 1, 50, 6.5)
        assert (r["goals"], r["goals_finished"], r["files"], r["first_time"]) == (1, 1, 3, 67)
        assert results(db, demo=True)["goals"] == 0


class Paid:
    name, model, price_in, price_out = "Paid", "smart", 2.0, 10.0

    def __init__(self, *texts):
        self.texts = list(texts)

    def complete(self, system, prompt):
        text = self.texts.pop(0)
        if isinstance(text, Exception):
            raise text
        return Answer.of(text, 1000, 100)


def test_every_try_is_counted_with_its_cost_and_its_agent(sessions):
    llm = LLM([Paid('nonsense', plan(("coo", [])).model_dump_json(), work().model_dump_json().join(['{"final": ', '}']), GOOD.model_dump_json().join(['{"final": ', '}']), REPORT.model_dump_json())], pause=0)
    engine = Engine(sessions, llm)
    with sessions() as db:
        run = Run(goal="Count what this costs")
        db.add(run)
        db.commit()
    while engine.step(run.id):
        pass
    with sessions() as db:
        assert db.get(Run, run.id).status == "done", db.get(Run, run.id).error
        rows = db.scalars(select(Usage).order_by(Usage.id)).all()
        assert [(u.agent, u.role, u.ok) for u in rows] == [("ceo", "worker", False), ("ceo", "worker", True), ("coo", "worker", True), ("ceo", "reviewer", True), ("ceo", "worker", True)]
        assert rows[0].cost == pytest.approx(0.003)
        r = results(db, demo=False)
        assert r["calls"] == 5 and r["tokens"] == 5500 and r["cost"] == pytest.approx(0.015) and r["services"][0]["failed"] == 1


def test_failed_calls_are_counted_too(sessions):
    error = httpx.HTTPStatusError("no", request=httpx.Request("POST", "https://x"), response=httpx.Response(401))
    engine = Engine(sessions, LLM([Paid(error)], pause=0))
    with sessions() as db:
        run = Run(goal="This key is wrong")
        db.add(run)
        db.commit()
    engine.step(run.id)
    with sessions() as db:
        assert db.get(Run, run.id).status == "paused" and [u.ok for u in db.scalars(select(Usage))] == [False]


def test_limit_for_one_day(sessions, monkeypatch):
    monkeypatch.setattr(config, "MAX_CALLS_PER_DAY", 1)
    with sessions() as db:
        db.add(Usage(agent="ceo", role="worker", provider="x", model="y"))
        db.commit()
    _, llm, run_id = start(sessions, plan(("coo", [])))
    assert "for one day" in load(sessions, run_id)[1].error and llm.asked == []


@pytest.mark.parametrize("kind, answer, tokens", [
    ("openai", {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}, (7, 3)),
    ("openai", {"choices": [{"message": {"content": "{}"}}]}, (0, 0)),
    ("anthropic", {"content": [{"type": "text", "text": "{}"}], "usage": {"input_tokens": 7, "output_tokens": 3}}, (7, 3)),
    ("gemini", {"candidates": [{"content": {"parts": [{"text": "{}"}]}}], "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 1, "thoughtsTokenCount": 2}}, (7, 3)),
])
def test_tokens_are_read_from_each_kind_of_service(kind, answer, tokens):
    service = connect(kind, "S", "https://example.com/v1", "key", "m")
    service.client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=answer)))
    text = service.complete("s", "p")
    assert text == "{}" and (text.tokens_in, text.tokens_out) == tokens


def test_price_of_a_saved_service_is_used(sessions):
    with sessions() as db:
        db.add(AIProvider(name="S", kind="openai", url="https://example.com/v1", key=lock("k"), model="m", price_in=1.5, price_out=6))
        db.commit()
    p = LLM(pause=0, sessions=sessions).providers[0]
    assert (p.price_in, p.price_out) == (1.5, 6)
