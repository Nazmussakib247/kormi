import pytest

from app.team.agents import AGENTS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, work

CASES = {
    "qa_manager": Case(
        good="A website may go live when it has no critical and no major bug.\n\nCritical: people cannot order or data gets lost.\nMajor: a page fails on phones.\nMinor: a spelling mistake. Write it down and fix it within a week.",
        bad="A website may go live when the team feels good about it.",
    ),
    "qc_inspector": Case(
        good="| Steps | Expected result |\n|---|---|\n| Right name and password | The home page opens |\n| Wrong password 4 times, then the right one | The home page opens |\n| Wrong password 5 times | The account is locked |\n| Right password while locked | A message says the account is locked |",
        bad="Try a few wrong passwords and see if it still works well.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("quality")


def test_blocking_words_other_than_critical_count():
    assert examine(FakeLLM(work("No launch with an open blocker. High severity needs a fix first."), GOOD), "qa_manager").passed


def test_a_test_plan_with_five_written_as_a_word():
    text = "Enter a wrong password five times. Expected: the account is locked and the user gets an email."
    assert examine(FakeLLM(work(text), GOOD), "qc_inspector").passed


def test_quality_checks_software_and_nobody_checks_themselves():
    assert AGENTS["software_engineer"].reviewer == "qa_manager"
    assert AGENTS["qa_manager"].reviewer == "cto" and AGENTS["qc_inspector"].reviewer == "qa_manager"


def test_reviewer_sees_every_check_and_must_not_accept_claimed_test_runs():
    with office() as sessions:
        db, _, _, llm = run_goal(sessions, plan(("qc_inspector", [])), work(CASES["qc_inspector"].good), GOOD, REPORT)
        assert "Does not claim a test was run when it was not" in llm.asked[2][1]
        db.close()
