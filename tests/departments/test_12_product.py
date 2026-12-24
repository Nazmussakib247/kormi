import pytest

from app.team.agents import AGENTS
from app.team.exam import examine
from app.team.tools import tools_for
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, work

CASES = {
    "product_manager": Case(
        good="1. As a patient I want to see free times, so I can choose one.\nAcceptance: only free times are shown.\n\n2. As a patient I want a message after booking.\nAcceptance: it arrives within a minute.\n\n3. As a receptionist I want to cancel a visit.\nAcceptance: the time is free again.",
        bad="Build a calendar, then a message system, then the cancel button.",
    ),
    "researcher": Case(
        good="Talk to 5 clinic owners for 20 minutes each.\n\n1. How did the last patient book?\n2. What happens when the phone is busy?\n3. What did you try before?\n4. Who writes the list?\n5. What would make you stop using a new system?",
        bad="Studies show that most clinics want online booking.",
    ),
    "product_designer": Case(
        good="At the top: the doctor and the day. Below it: large buttons with the free times.\n\nEmpty day: \"No free time on this day\" and a button for the next free day.\nError: \"This time was just taken. Choose another one.\"\nOne main button: Book this time.",
        bad="A clean, modern screen with a calendar and nice rounded buttons.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("product")


@pytest.mark.parametrize("words", [
    "Loading, empty and error states are shown.", "When all slots are full, show the next day. If saving fails, say so.",
    "No slots left: offer another day. If the connection is lost, keep the choice.",
])
def test_designer_may_name_the_special_screens_in_other_words(words):
    assert examine(FakeLLM(work(f"The patient picks a time. {words}"), GOOD), "product_designer").passed


def test_story_with_an():
    text = "**As an owner**, I want a daily list.\nAcceptance criteria: it is ready at 8:00."
    assert examine(FakeLLM(work(text), GOOD), "product_manager").passed


def test_researcher_knows_it_has_no_internet():
    a = AGENTS["researcher"]
    assert "no internet access" in a.job and "find_businesses" not in tools_for(a, False)
    assert any("remembered facts" in c for c in a.checks)


def test_design_reaches_the_engineer():
    with office() as sessions:
        db, run, _, llm = run_goal(sessions, plan(("product_designer", []), ("software_engineer", [1])), work("One main button: Book this time."), GOOD, work("The button calls the booking page."), GOOD, REPORT)
        assert run.status == "done" and "One main button: Book this time." in llm.asked[3][2]
        db.close()
