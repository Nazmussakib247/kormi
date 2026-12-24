import pytest

from app.team.agents import AGENTS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff, sums
from tests.test_engine import GOOD, FakeLLM, plan, work

CASES = {
    "hr_manager": Case(
        good="# Leave policy\n\n- Casual leave: ten days per year. Ask at least two days before.\n- Sick leave: 14 days per year. Tell your manager the same morning.\n- The manager answers within one day.",
        bad="Everyone gets 20 days of leave per year. Ask one day before.",
    ),
    "recruiter": Case(
        good="**Junior web developer, NeXora Technologies, Khulna**\n\nYou build pages with HTML, CSS and JavaScript.\n\nSalary: Tk 25,000 per month. We welcome everyone who can do the work.\n\nSend your CV to jobs@example.com.",
        bad="We need a junior developer who knows HTML and JavaScript. Unmarried people only. Salary 25,000 taka. Write to jobs@example.com.",
    ),
    "payroll_officer": Case(
        good="| Name | Basic | Overtime | Unpaid | Net |\n|---|---|---|---|---|\n| Rafi | 30,000 | 1,200 | 1,000 | 30,200 |\n| Mitu | 26,000 | 400 | 0 | 26,400 |\n| **Total** | | | | **56,600** |",
        bad="| Name | Net |\n|---|---|\n| Rafi | 31,200 |\n| Mitu | 26,400 |\n| Total | 57,600 |",
        sums=["30000 + 6*200 - 1000", "26000 + 2*200", "30200 + 26400"],
    ),
    "training_officer": Case(
        good="Week 1: what Git keeps and the first commit.\nWeek 2: branches and merging.\nWeek 3: pull requests and conflicts.\nWeek 4: a check. Everyone fixes a conflict in a small project without help.",
        bad="Watch some videos about Git whenever there is time.",
    ),
    "admin_officer": Case(
        good="**Notice**\n\nThe office is closed on 26 March for Independence Day. We open again on 27 March at the usual time.\n\nFor urgent work, call the support manager.",
        bad="The office is closed for the holiday. We open again soon.",
    ),
    "receptionist": Case(
        good="To Mr Karim: Thank you for your message. An online shop costs 60,000 taka. You are welcome on Sunday at 11 am.\n\nNote to Sales: Mr Karim comes on Sunday at 11 am about an online shop.",
        bad="Hello, please come whenever you like and we will talk about it.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("hr")


def test_salary_sheet_in_bangla_digits_is_read_correctly():
    text = "| রাফি | ৩০,২০০ |\n| মিতু | ২৬,৪০০ |\n| মোট | ৫৬,৬০০ |"
    assert examine(FakeLLM(*sums(CASES["payroll_officer"]), work(text), GOOD), "payroll_officer").passed


def test_payroll_goes_to_audit_and_not_to_its_own_manager():
    assert AGENTS["payroll_officer"].reviewer == "internal_auditor"
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("payroll_officer", [])), work("The net salary of Rafi is 30200"))
        assert "use the calculator" in run.error
        db.close()


def test_reviewers_of_hr_work_are_told_to_look_for_discrimination():
    for key in CASES:
        assert any("differently by gender, age, religion" in c for c in AGENTS[key].checks)
