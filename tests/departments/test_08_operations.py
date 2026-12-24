import pytest

from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, work

CASES = {
    "operations_manager": Case(
        good="We have 120 useful hours next week and the work needs 138, so 18 hours are missing.\n\nMove the blog redesign to the week after. That frees 20 hours.",
        bad="We have 160 hours next week and need 138, so there is time left.",
        sums=["4 * 5 * 6", "138 - 120"],
    ),
    "project_manager": Case(
        good="**In the scope:** 5 pages, a contact form, basic search settings.\n**Not in the scope:** online payment, writing texts, photos.\n\nWeek 1: design approved.\nWeek 2: all pages built.\nWeek 3: testing on phones, fixes, launch.",
        bad="Week 1 design, week 2 building, week 3 launch. We do everything the shop asks for.",
    ),
    "production_manager": Case(
        good="3 websites x 4 days = 12 building days. Two builders share the work, so the shortest time is 6 working days.",
        bad="12 building days, so everything is ready after 12 days.",
        sums=["3 * 4", "12 / 2"],
    ),
    "supervisor": Case(
        good="Work order for tomorrow: four computers.\n\n[ ] Install all updates\n[ ] Install the antivirus and run one scan\n[ ] Connect the printer and print a test page\n[ ] Create one user account for each person\n\nIf something fails, write the message down and call the supervisor.",
        bad="Please set up the computers tomorrow and tell me when it is done.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("operations")


@pytest.mark.parametrize("words", ["What we leave out: payments.", "Out of scope: payments.", "Excluded: payments.", "The price doesn't include payments.", "Not part of this project: payments."])
def test_different_ways_to_name_the_limits_of_a_project(words):
    assert examine(FakeLLM(work(f"5 pages in 3 weeks. {words} Week 3: testing."), GOOD), "project_manager").passed


def test_a_plan_goes_from_manager_to_supervisor():
    with office() as sessions:
        db, run, tasks, llm = run_goal(sessions, plan(("operations_manager", []), ("production_manager", [1]), ("supervisor", [2])),
                                       work("Move the blog to a later week."), GOOD, work("Builder A does the shop."), GOOD, work("Work order: build the shop."), GOOD, REPORT)
        assert run.status == "done" and [t.status for t in tasks] == ["approved"] * 3
        assert "Move the blog to a later week." in llm.asked[3][2] and "Builder A does the shop." in llm.asked[5][2]
        assert "Move the blog to a later week." not in llm.asked[5][2]
        assert "Other approved tasks you can read: 1." in llm.asked[5][2]
        db.close()


def test_agents_are_told_never_to_claim_physical_work():
    with office() as sessions:
        db, _, _, llm = run_goal(sessions, plan(("supervisor", [])), work(CASES["supervisor"].good), GOOD, REPORT)
        assert "write a work order for that person. Never say it is done" in llm.asked[1][1]
        db.close()
