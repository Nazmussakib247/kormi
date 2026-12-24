import pytest

from app.team.agents import AGENTS
from app.team.tools import tools_for
from tests.departments.common import Case, check_agent, office, run_goal, staff, type_step
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, use, work

CASES = {
    "audit_manager": Case(
        good="1. High: everyone shares one admin password. Nobody can say who did what.\n2. Medium: 9,000 of 60,000 taka has no receipt. That is 15 percent.\n3. Low: reports come 2 days late.",
        bad="Late reports are the worst problem. About a tenth of the expenses has no receipt.",
        sums=["9000 / 60000 * 100"],
    ),
    "internal_auditor": Case(
        good="The lines add up to 44,000 taka: 25,000 + 4,000 + 15,000. The invoice says 45,000, so it is 1,000 taka too high.",
        bad="The invoice total of 45,000 taka is right. No findings.",
        sums=["25000 + 2*2000 + 15000", "45000 - 44000"],
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("audit")


def test_auditor_reviews_money_work_with_its_own_calculator():
    assert {a.key for a in AGENTS.values() if a.reviewer == "internal_auditor"} == {"accountant", "payroll_officer"}
    assert "calculator" in tools_for(AGENTS["internal_auditor"], reviewing=True)
    assert "remember" not in tools_for(AGENTS["internal_auditor"], reviewing=True)
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("accountant", [])), use("calculator", expression="25000 + 6000"),
                                 work("The invoice total is 31000 taka."), GOOD)
        assert "use the calculator" in run.error
        db.close()


def test_audit_can_read_the_work_it_has_to_check():
    """An audit task in the same goal gets the finished document, whole."""
    long = "The expense list of this month. " + "Paper 100 taka. " * 500 + "Last line: 7,777 taka."
    with office() as sessions:
        db, run, tasks, llm = run_goal(sessions, plan(("cashier", []), ("internal_auditor", [1])), use("calculator", expression="1 + 1"), work(long),
                                       type_step("calculator", expression="1 + 1"), GOOD, use("read_task", number=1, part=2), use("calculator", expression="1 + 1"),
                                       work("Every line has a figure, 2 findings."), type_step("calculator", expression="1 + 1"), GOOD, REPORT)
        assert run.status == "done", run.error
        assert "Cut here" in llm.asked[5][2] and "7,777" not in llm.asked[5][2]
        assert "part 2 of 2" in llm.asked[6][2]
        assert "7,777" in " ".join(prompt for _, _, prompt in llm.asked[5:8])
        db.close()
