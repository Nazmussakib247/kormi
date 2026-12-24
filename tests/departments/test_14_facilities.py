import pytest

from app.team.agents import AGENTS, DEPARTMENTS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, work

CASES = {
    "maintenance_engineer": Case(
        good="Work order for the electrician: two air conditioners.\n\n1. Turn off the power at the switchboard and check that it is off.\n2. Clean the filters.\n3. Check the cables and the drain.\n4. Turn the power on and measure the cold air.\n\nIf a cable is burnt, stop and call the operations manager.",
        bad="Clean the filters of 2 air conditioners once a year.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("facilities")


@pytest.mark.parametrize("words", ["Switch the breaker off first.", "Turn the power off first.", "Isolate the supply first.", "Unplug the unit first."])
def test_other_ways_to_say_power_off(words):
    assert examine(FakeLLM(work(f"For the electrician, 2 units. {words} Then clean the filters."), GOOD), "maintenance_engineer").passed


def test_jobs_for_people_are_never_agents():
    people = {p for d in DEPARTMENTS for p in d.people}
    assert people == {"Board of Directors", "Machine operator", "Worker", "Driver", "Electrician", "Security guard", "Cleaner"}
    assert not people & {a.name for a in AGENTS.values()}
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("electrician", [])))
        assert "unknown agent" in run.error
        db.close()


def test_safety_is_part_of_every_review():
    with office() as sessions:
        db, _, _, llm = run_goal(sessions, plan(("maintenance_engineer", [])), work(CASES["maintenance_engineer"].good), GOOD, REPORT)
        assert "Dangerous work is given only to a trained person" in llm.asked[2][1]
        assert "The checklist says what to do if something is wrong" in llm.asked[2][1]
        db.close()
