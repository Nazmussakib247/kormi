import pytest

from app.team.agents import AGENTS
from app.team.exam import examine
from tests.departments.common import Case, check_agent, office, run_goal, staff
from tests.test_engine import GOOD, FakeLLM, plan, use, work

CASES = {
    "procurement_manager": Case(
        good="| | A | B |\n|---|---|---|\n| Hosting for one year | 6,000 | 4,800 |\n| Backup for one year | 0 | 1,500 |\n| Total | 6,000 | 6,300 |\n\nA is 300 taka cheaper. Check both prices with the sellers.",
        bad="B is cheaper, because it costs only 4,800 taka per year.",
        sums=["500 * 12", "4800 + 1500"],
    ),
    "purchase_officer": Case(
        good="| Item | Quantity | Price each | Amount |\n|---|---|---|---|\n| Monitor | 2 | 14,500 | 29,000 |\n| Keyboard | 2 | 900 | 1,800 |\n| Total | | | 30,800 |\n\nNeeded for two new desks. Confirm the prices before ordering.",
        bad="Please buy 2 monitors and 2 keyboards for 15,400 taka.",
        sums=["2*14500 + 2*900"],
    ),
    "warehouse_manager": Case(
        good="We use 12 cables during the 2 weeks of delivery. With 4 in reserve we order again when 16 cables are left.",
        bad="Order again when 12 cables are left.",
        sums=["6 * 2 + 4"],
    ),
    "logistics_officer": Case(
        good="For the driver:\n\n1. Shop A, before 11:00.\n2. Shop C, between 11:00 and 13:00.\n3. Shop B, after 14:00.\n\nCarry the delivery note and a pen for each shop.",
        bad="Drive to B first, then to C, and to the last shop in the evening.",
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("supply")


@pytest.mark.parametrize("text, fine", [
    ("Order for the driver: Shop A, then Shop C, then Shop B.", True),
    ("Order for the driver: Shop A, then Shop B, then Shop C.", False),
    ("A plan for all. Order for the driver: Shop B, Shop C, Shop A. Call B before you go.", False),
])
def test_delivery_order(text, fine):
    assert examine(FakeLLM(work(text), GOOD), "logistics_officer").passed is fine


def test_a_purchase_table_that_does_not_add_up_is_stopped():
    wrong = CASES["purchase_officer"].good.replace("30,800", "31,800")
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("purchase_officer", [])), use("calculator", expression="2*14500 + 2*900"), work(wrong))
        assert "rows give 30800" in run.error
        db.close()


def test_a_wrong_line_amount_is_stopped():
    """2 x 14,500 is 29,000. A total that matches a wrong line would still cost money."""
    wrong = CASES["purchase_officer"].good.replace("29,000", "39,000").replace("30,800", "40,800")
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("purchase_officer", [])), use("calculator", expression="2*14500 + 2*900"), work(wrong))
        assert "29000" in run.error
        db.close()


def test_people_who_handle_prices_should_use_the_calculator():
    assert AGENTS["procurement_manager"].must_calculate and AGENTS["purchase_officer"].must_calculate
