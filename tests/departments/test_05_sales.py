import pytest
from sqlalchemy import select

from app.db import Company, Email, Lead, Run
from app.leads.places import whatsapp_number
from app.team.agents import AGENTS
from app.team.engine import Action, owner_decision, send_queued_emails
from app.team.tools import tools_for
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, REPORT, plan, use, work


def email(lead_id, body, subject="A question about your shop"):
    return Action(type="send_email", lead_id=lead_id, subject=subject, body=body)


def score(lead_id, value, reason="Asked for an online shop"):
    return Action(type="score_lead", lead_id=lead_id, score=value, reason=reason)


def message(lead_id, body="Hello, do your customers ask to order from home?"):
    return Action(type="write_message", lead_id=lead_id, body=body)


CASES = {
    "sales_manager": Case(
        good="We need 8 sales, because 320,000 / 40,000 = 8. We win 1 of 4 offers, so we need 32 offers. In a quarter of 13 weeks that is about 3 offers per week.",
        bad="We need 8 sales, so 16 offers are enough.",
        sums=["320000 / 40000", "8 * 4"],
    ),
    "territory_manager": Case(
        good="1. Khulna Dental on Sunday: the support plan ends soon.\n2. Rina Fashion on Monday: loses paper orders.\n3. Old Town Books on Tuesday.\n\nDo not visit Quick Loans Online. They only sent an advert.",
        bad="Visit Quick Loans Online first, because they wrote to us.",
    ),
    "lead_generator": Case(
        good="Khulna Dental and Rina Fashion fit best. Quick Loans Online is not a lead.",
        bad="All four are equally good leads for us this month.",
        actions=[score(1, 85), score(2, 80), score(3, 45), score(4, 0)],
        bad_actions=[score(1, 60), score(2, 60), score(3, 60), score(4, 60)],
    ),
    "sales_executive": Case(
        good="One email to Rina about lost paper orders.",
        bad="One email to Rina with a special offer.",
        actions=[email(1, "Hello Rina,\n\nYou told us some paper orders get lost. An online shop keeps every order in one list.\n\nMay I show you one this week?")],
        bad_actions=[email(1, "Hello Rina,\n\nWe guarantee double sales. Buy a website today!")],
    ),
    "key_account_manager": Case(
        good="One email to Dr Hasan about the support plan and online booking.",
        bad="One email to Rina about websites and shops.",
        actions=[email(2, "Hello Dr Hasan,\n\nYour support plan ends on 31 December. Shall we continue it for the same 2,000 taka per month?")],
        bad_actions=[email(1, "Hello Rina, would you like a website for your shop?")],
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("sales")


def test_only_the_right_people_have_each_power():
    assert {k for k, a in AGENTS.items() if "send_email" in a.actions} == {"sales_executive", "key_account_manager"}
    assert {k for k, a in AGENTS.items() if "add_lead" in a.actions} == {"lead_generator"}
    assert {k for k, a in AGENTS.items() if "find_businesses" in tools_for(a, False)} == {"lead_generator", "territory_manager"}


def test_from_the_map_to_a_whatsapp_message():
    with office() as sessions:
        add = Action(type="add_lead", place_id="node/1", score=75, reason="Dentist without a website on the map")
        db, run, _, _ = run_goal(sessions, plan(("lead_generator", [])), use("find_businesses", kind="dentist", place="Khulna"),
                                 work("One new clinic found in Khulna.", [add]), GOOD, REPORT)
        assert run.status == "done", run.error
        lead = db.scalar(select(Lead).where(Lead.place_id == "node/1"))
        assert lead.status == "found" and whatsapp_number(lead.phone) == "8801900000000"
        number = lead.id
        assert "has not accepted" in run_goal(sessions, plan(("sales_executive", [])), work("A message for the clinic.", [message(number)]))[1].error
        lead.status = "good"
        db.commit()
        db.close()
        db, run, _, _ = run_goal(sessions, plan(("sales_executive", [])), work("A message for the clinic.", [message(number)]), GOOD, REPORT)
        assert run.status == "done", run.error
        assert db.scalars(select(Email)).all() == []
        db.close()


def test_email_waits_for_the_owner_then_goes_once_and_not_again_for_days():
    with office() as sessions:
        db, run, (task,), llm = run_goal(sessions, plan(("sales_executive", [])), work("An email to Rina.", CASES["sales_executive"].actions), GOOD)
        assert run.status == "waiting_owner"
        from app.team.engine import Engine
        owner_decision(db, Engine(sessions, llm), task, "approve")
        sent = []
        send_queued_emails(sessions, lambda *a: sent.append(a))
        send_queued_emails(sessions, lambda *a: sent.append(a))
        assert [s[0] for s in sent] == ["rina@example.com"]
        db.close()
        assert "already contacted" in run_goal(sessions, plan(("sales_executive", [])), work("A second email.", CASES["sales_executive"].actions))[1].error


def test_follow_up_is_possible_after_the_gap_and_the_agent_sees_the_days():
    from datetime import timedelta
    from app.db import now
    with office() as sessions:
        with sessions() as db:
            db.get(Lead, 1).emailed_at = now() - timedelta(days=5)
            db.get(Lead, 1).status = "contacted"
            db.commit()
        db, run, _, llm = run_goal(sessions, plan(("sales_executive", [])), use("list_leads", query="rina"), work("A follow up.", CASES["sales_executive"].actions), GOOD)
        assert run.status == "waiting_owner", run.error
        assert '"days_since_contact": 5' in llm.asked[2][2]
        db.close()


def test_same_lead_does_not_get_an_email_and_a_message_together():
    with office() as sessions:
        with sessions() as db:
            db.get(Lead, 1).phone = "01700000000"
            db.commit()
        both = [email(1, "Hello Rina, may I show you an online shop this week?"), message(1)]
        db, run, _, _ = run_goal(sessions, plan(("sales_executive", [])), work("Email and message to Rina.", both))
        assert "both an email and a message" in run.error
        db.close()


def test_two_tasks_cannot_write_to_the_same_lead_in_one_goal():
    with office() as sessions:
        with sessions() as db:
            db.get(Company, 1).auto_send = True
            db.commit()
        letter = CASES["sales_executive"].actions
        db, run, _, _ = run_goal(sessions, plan(("sales_executive", []), ("key_account_manager", [])), work("An email to Rina.", letter), GOOD, work("Another email to Rina.", letter), GOOD, REPORT)
        sent = []
        send_queued_emails(sessions, lambda *a: sent.append(a))
        assert len(sent) <= 1
        db.close()
