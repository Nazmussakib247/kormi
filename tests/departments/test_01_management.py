import pytest

from app.team.agents import AGENTS, CEO, WORKERS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, work

CASES = {
    "coo": Case(
        good="Testing is the bottleneck: work waits 4 days there because one person tests.\n\n1. Train a second tester this week.\n2. Give small fixes to the builder.\n3. Measure the waiting time again after two weeks.",
        bad="Design is slow, so hire another designer.",
    ),
    "cfo": Case(
        good="We lose 20,000 taka per month. With 120,000 taka in the bank the money lasts 6 months.\n\nCut 8,000 of monthly cost and add one support customer per week.",
        bad="We lose 20,000 taka per month, so the money lasts 12 months.",
        sums=["110000 - 90000", "120000 / 20000"],
    ),
    "cto": Case(
        good="Use Python with FastAPI and a PostgreSQL database, with plain JavaScript in the browser. The team knows both languages, so nobody has to learn a new stack.",
        bad="Use Ruby on Rails, because it is popular.",
    ),
    "cmo": Case(
        good="Focus on dental clinics. They lose patients when the phone is busy, and one booking system pays for itself.\n\nPositioning: patients book a visit while your phone is busy.",
        bad="Focus on tea stalls, because there are more of them.",
    ),
    "chro": Case(
        good="Two developers at 35,000 taka cost 840,000 taka per year.\n\nBefore hiring, settle the workload for the next 6 months, the trial period and who trains them.",
        bad="Two developers cost 420,000 taka per year.",
        sums=["2 * 35000 * 12"],
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) | {CEO} == staff("management")


def test_ceo_plans_reports_and_never_gets_a_task():
    assert CEO not in WORKERS and AGENTS[CEO].reviewer == "owner"
    with office() as sessions:
        db, run, tasks, llm = run_goal(sessions, plan(("cto", []), ("cmo", [1])), work("Python and a database"), GOOD, work("Focus on clinics first"), GOOD, REPORT)
        assert run.status == "done" and run.report == REPORT.report
        assert [t.depends_on for t in tasks] == [[], [1]]
        for agent in WORKERS.values():
            assert f"- {agent.key}: {agent.job}" in llm.asked[0][1]
        assert "Focus on clinics first" in llm.asked[-1][2]
        db.close()
    with office() as sessions:
        assert "unknown agent 'ceo'" in run_goal(sessions, plan((CEO, [])))[1].error


def test_ceo_exam():
    assert examine(FakeLLM(plan(("content_writer", []), ("finance_manager", []), ("project_manager", [2])), GOOD), CEO).passed
    assert not examine(FakeLLM(plan(("content_writer", [])), GOOD), CEO).passed
