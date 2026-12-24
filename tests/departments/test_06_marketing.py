import pytest

from app.team.agents import AGENTS
from app.team.exam import examine
from app.team.tools import tools_for
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, FakeLLM, plan, work

CASES = {
    "marketing_manager": Case(
        good="| Week | What | Budget |\n|---|---|---|\n| 1 | Clinic visits with a leaflet | 2,000 |\n| 2 | Facebook ads for clinics | 3,500 |\n| 3 | Ads again, best text only | 3,500 |\n| 4 | Follow-up calls | 1,000 |\n| Total | | 10,000 |",
        bad="Spend about 5,000 taka on ads for clinics and see what happens.",
    ),
    "brand_manager": Case(
        good="NeXora Technologies sounds like a helpful neighbour.\n\nWe say: your patients can book at night.\nWe do not say: a revolutionary platform.\n\nWe say: it takes 3 weeks.\nWe do not say: super fast.\n\nWe say: ask us anything.\nWe do not say: contact our experts.",
        bad="Our voice is friendly, modern and professional in every channel.",
    ),
    "digital_marketer": Case(
        good="Ad 1: Clinic booking, day and night.\nAd 2: Patients book, you treat.\nAd 3: A booking page for your dental clinic.\n\nKeywords: clinic website, dental booking, doctor appointment online, clinic software, book dentist, clinic Khulna, online serial, patient booking.",
        bad="Run ads on the internet and choose good words that people like.",
    ),
    "content_writer": Case(
        good="Your phone rings while you treat a patient. Nobody answers. The caller tries the next clinic.\n\nA booking page answers for you, also at night. Write to us and we will show you one.",
        bad="80% of patients hang up when the phone is busy. We guarantee more patients.",
    ),
    "graphic_designer": Case(
        good='Size: 1080 x 1080 pixels.\nText, large and centred: "Book online. Skip the call."\nPicture: a phone lying face down next to a calendar.\nColours: dark blue and warm yellow.\nLogo: bottom right, small.',
        bad='A nice square picture with the text "Book online today".',
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("marketing")


def test_other_ways_to_write_a_picture_size_are_accepted():
    text = 'A 1080x1080 px square. Text: "Book online. Skip the call." Dark blue background.'
    assert examine(FakeLLM(work(text), GOOD), "graphic_designer").passed


def test_marketing_sees_leads_but_cannot_write_to_them():
    for key in CASES:
        assert "list_leads" in tools_for(AGENTS[key], False) and set(AGENTS[key].actions) <= {"publish_post"}


def test_budget_that_does_not_add_up_is_stopped():
    text = "| Week | Budget |\n|---|---|\n| 1 | 4,000 |\n| 2 | 5,000 |\n| Total | 10,000 |"
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("marketing_manager", [])), work(text))
        assert "rows give 9000" in run.error
        db.close()


def test_writer_gets_the_brand_rules_from_an_earlier_task():
    rules = "We say: your patients can book at night."
    with office() as sessions:
        db, run, _, llm = run_goal(sessions, plan(("brand_manager", []), ("content_writer", [1])), work(rules), GOOD, work(CASES["content_writer"].good), GOOD, REPORT)
        assert run.status == "done" and rules in llm.asked[3][2]
        db.close()
