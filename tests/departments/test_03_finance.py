import pytest

from app.team.agents import AGENTS
from tests.departments.common import Case, check_agent, office, run_goal, staff, type_step
from tests.test_engine import GOOD, REPORT, plan, use, work

CASES = {
    "finance_manager": Case(
        good="| Item | Days | Cost |\n|---|---|---|\n| Design | 6 | 9,000 |\n| Building | 14 | 21,000 |\n| Testing | 4 | 6,000 |\n| Work | 24 | 36,000 |\n\nWith 5,000 for hosting the cost is 41,000 taka. The price is 60,000, so the profit is 19,000 taka.",
        bad="The work costs 36,000 taka. With hosting it is 41,000 taka, so the profit is 24,000 taka.",
        sums=["(6 + 14 + 4) * 1500", "36000 + 5000", "60000 - 41000"],
    ),
    "accountant": Case(
        good="**Invoice draft, Khulna Dental**\n\n| Item | Amount |\n|---|---|\n| Website, 5 pages | 25,000 |\n| Support, 3 months | 6,000 |\n| **Total** | **31,000** |\n\nPaid before the start: 12,500\nStill due: 18,500 taka",
        bad="Total 31,000 taka. Paid: 15,500. Still due: 15,500 taka.",
        sums=["25000 + 3*2000", "25000 / 2", "31000 - 12500"],
    ),
    "tax_officer": Case(
        good="VAT on sales: 30,000 taka (15 percent of 200,000).\nVAT paid on purchases: 8,000 taka.\nTo pay: 22,000 taka.\n\nPlease confirm the rate with the tax office before filing.",
        bad="VAT to pay: 30,000 taka. File it now.",
        sums=["200000 * 0.15", "30000 - 8000"],
    ),
    "cashier": Case(
        good="| Entry | In | Out |\n|---|---|---|\n| Opening | 5,000 | |\n| Received | 12,500 | |\n| Received | 2,000 | |\n| Paid | | 3,400 |\n| Paid | | 1,150 |\n\nClosing balance: 14,950 taka",
        bad="Closing balance: 15,950 taka after all receipts and payments.",
        sums=["5000 + 12500 + 2000 - 3400 - 1150"],
    ),
}


@pytest.mark.parametrize("key", CASES)
def test_agent(key):
    check_agent(key, CASES[key])


def test_whole_department_is_covered():
    assert set(CASES) == staff("finance")


def test_everyone_in_finance_must_use_the_calculator():
    for key in CASES:
        assert AGENTS[key].must_calculate
        with office() as sessions:
            db, run, _, _ = run_goal(sessions, plan((key, [])), work("The total is 1100 taka for this month"))
            assert "use the calculator" in run.error
            db.close()


WRONG = "| Item | Cost |\n|---|---|\n| Design | 9,000 |\n| Building | 21,000 |\n| **Total** | **31,000** |"


def test_a_wrong_total_in_a_table_is_caught_by_code():
    """The agent used the calculator once, but the table still does not add up, and the reviewer missed it."""
    with office() as sessions:
        db, run, _, _ = run_goal(sessions, plan(("accountant", [])), use("calculator", expression="1 + 1"), work(WRONG),
                                 type_step("calculator", expression="1 + 1"), GOOD, REPORT)
        assert "does not add up" in run.error
        db.close()
