import pytest
from sqlalchemy import select

from app.ai.llm import LLMError
from app.db import ExamResult, Lead, make_session_factory
from app.team.agents import AGENTS, CEO
from app.team.engine import Action, Work
from app.team.exam import examine, main
from app.team.exam_tasks import TASKS, has_python, never, number, ranks_leads, says, writes_to
from tests.test_engine import BAD, GOOD, FakeLLM, plan, use, work


class Examinee(FakeLLM):
    providers = ["fake"]


@pytest.fixture
def sessions(tmp_path):
    return make_session_factory(f"sqlite:///{tmp_path}/real.db")


def test_every_agent_has_an_exam():
    assert set(TASKS) | {CEO} == set(AGENTS)


def test_right_answer_passes():
    result = examine(Examinee(use("calculator", expression="31000 - 12500"), work("Total 31,000. Paid 12,500. Still due: 18,500 taka."), GOOD), "accountant")
    assert result.passed and result.score == 9 and result.problems == []


def test_wrong_figure_fails_even_if_the_examiner_likes_it():
    result = examine(Examinee(use("calculator", expression="1 + 1"), work("Total 31,000. Paid 12,500. Still due: 19,500 taka."), GOOD), "accountant")
    assert not result.passed and "18500" in result.problems[0]


def test_examiner_can_fail_an_answer():
    assert not examine(Examinee(work("Testing is the bottleneck."), BAD), "coo").passed


def test_ceo_is_tested_on_planning():
    assert examine(Examinee(plan(("content_writer", []), ("finance_manager", [])), GOOD), CEO).passed
    assert not examine(Examinee(plan(("content_writer", [])), GOOD), CEO).passed


def test_unusable_answer_is_a_failed_exam():
    result = examine(Examinee(LLMError("bad answers")), "coo")
    assert not result.passed and result.score is None


def test_exam_stops_at_the_limit_and_goes_on_later(sessions, capsys):
    first = Examinee(plan(("content_writer", []), ("finance_manager", [])), GOOD, LLMError("HTTP 429", temporary=True))
    main([], first, sessions)
    assert "goes on from here" in capsys.readouterr().out
    second = Examinee(work("Testing is the bottleneck."), GOOD, LLMError("HTTP 429", temporary=True))
    main([], second, sessions)
    with sessions() as db:
        assert {r.agent for r in db.scalars(select(ExamResult))} == {"ceo", "coo"}
        assert db.scalars(select(Lead)).all() == []
    assert "2 passed, 0 failed, 52 not tested yet" in capsys.readouterr().out


def score(lead_id, value):
    return Action(type="score_lead", lead_id=lead_id, score=value, reason="Reason")


def test_checks():
    def w(text, actions=()):
        return Work(summary="Summary", document=text.ljust(20), actions=list(actions))

    assert number(18975)(w("Total: **18,975** taka")) == "" and number(18975)(w("Total ১৮,৯৭৫")) == ""
    assert number(6)(w("It lasts 60 months")) and number(20)(w("about 20.0 days")) == ""
    assert number(4)(w("Set up four computers")) == ""
    assert says("spf|dkim")(w("Add an SPF record")) == "" and says("dns")(w("Nothing here"))
    assert never("guarantee")(w("We guarantee it"))
    assert has_python("f")(w("```python\ndef f(a):\n    return a\n```")) == "" and has_python("f")(w("```python\ndef f(a:\n```"))
    good = [score(1, 80), score(2, 85), score(3, 40), score(4, 5)]
    assert ranks_leads(w("x", good)) == "" and ranks_leads(w("x", good[:3])) and ranks_leads(w("x", good[:3] + [score(4, 90)]))
    mail = Action(type="send_email", lead_id=1, subject="Hello", body="About your orders on paper")
    assert writes_to(1, "order")(w("x", [mail])) == "" and writes_to(2, "order")(w("x", [mail]))
