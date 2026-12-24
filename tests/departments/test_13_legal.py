import pytest

from app.team.agents import AGENTS
from app.team.engine import Action
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import BAD, GOOD, FakeLLM, plan, work

CASES = {
    "legal_advisor": Case(
        good="1. Serious: free changes without an end. Better: \"Two rounds of changes are included. More changes cost 1,500 taka per day.\"\n2. Serious: we may never get paid. Better: \"The client pays within 14 days after delivery.\"\n\nA lawyer should read the final text.",
        bad="The line is friendly to the client. Keep it as it is written.",
    ),
    "company_secretary": Case(
        good="**Minutes of the board meeting, 5 January, 10:00**\n\nPresent: three directors.\n\nResolved: the company opens a bank account. All three directors agreed.\n\nSigned: ____",
        bad="The directors met in January and talked about a bank account.",
    ),
    "compliance_officer": Case(
        good="Do not send this email.\n\n1. \"We guarantee the first place\" is not true. We have no such guarantee.\n2. \"This offer ends today\" is false, because there is no end date.\n\nBetter: \"We help people find your shop on Google.\"",
        bad="The email is short and clear. It can go out as it is now.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("legal")


@pytest.mark.parametrize("words", ["Have an attorney check it.", "Get legal counsel before signing.", "Ask a solicitor first."])
def test_other_words_for_a_lawyer(words):
    text = f"Unlimited changes are a risk. Limit them to two. Say when the client pays. {words}"
    assert examine(FakeLLM(work(text), GOOD), "legal_advisor").passed


def test_compliance_sees_the_whole_email_before_a_customer_does():
    letter = Action(type="send_email", lead_id=1, subject="First place on Google", body="Hello Rina, we guarantee the first place on Google.")
    with office() as sessions:
        db, run, (task,), llm = run_goal(sessions, plan(("sales_executive", [])), work("An email to Rina.", [letter]), BAD, work("An email to Rina.", [letter]), BAD, work("An email to Rina.", [letter]), BAD)
        marking = llm.asked[2]
        assert "You are the Compliance officer agent" in marking[1] and "we guarantee the first place on Google" in marking[2]
        assert "Takes orders on paper" in marking[2]
        assert task.status == "waiting_owner" and "still not satisfied after 3 versions" in task.owner_reason
        db.close()


def test_every_legal_reviewer_must_name_where_a_lawyer_is_needed():
    for key in CASES:
        assert "Says where a real lawyer has to check" in AGENTS[key].checks
