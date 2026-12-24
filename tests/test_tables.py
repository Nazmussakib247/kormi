import pytest

from app.team.tables import wrong_total


def table(*rows, header="Item | Cost"):
    return "\n".join([f"| {header} |", "|---|---|", *[f"| {r} |" for r in rows]])


@pytest.mark.parametrize("document", [
    table("A | 9,000", "B | 21,000", "**Total** | **30,000**"),
    table("ক | ৯,০০০", "খ | ২১,০০০", "মোট | ৩০,০০০"),
    table("A | Tk 1,23,456", "B | 44 taka", "Total | ৳1,23,500"),
    table("A | 100", "B | 50", "Subtotal | 150", "VAT | 15", "Total | 165"),
    table("A | 33.3", "B | 33.3", "C | 33.3", "Total | 100"),
    table("A | 100", "B | 50", "Discount | 20", "Total | 130"),
    table("A | 100", "B | free", "Total | 100"),
    table("A | 500", "B | 700", "Total | 9", header="Item | Unit price"),
    table("A | 1", "Total | 5"),
    table("Messages | 20", "Calls | 10", "Total visits | 400"),
    "No table here. Total 5.",
])
def test_right_or_unclear_tables_pass(document):
    assert wrong_total(document) == ""


@pytest.mark.parametrize("document, says", [
    (table("A | 9,000", "B | 21,000", "**Total** | **31,000**"), "30000"),
    (table("ক | ৯,০০০", "খ | ২১,০০০", "মোট | ৩১,০০০"), "30000"),
    (table("A | 100", "B | 50", "Subtotal | 160", "VAT | 15", "Total | 175"), "150"),
    (table("A | 100", "B | 50", "Subtotal | 150", "VAT | 15", "Total | 170"), "165"),
    ("Text\n\n| Name | Days | Cost |\n|:--|--:|--:|\n| A | 2 | 10 |\n| B | 3 | 20 |\n| Total | 5 | 40 |\n\nMore", '"Cost"'),
])
def test_wrong_totals_are_found(document, says):
    assert "does not add up" in wrong_total(document) and says in wrong_total(document)


@pytest.mark.parametrize("line, fine", [
    ("Monitor | 2 | 14,500 | 29,000", True), ("Monitor | 2 | 14,500 | 39,000", False), ("Monitor | ২ | ১৪,৫০০ | ২৯,০০০", True),
    ("Paper | 3 | 0.33 | 1", True), ("Setup | 1 | free | 0", True), ("Monitor | 2 | | 29,000", True),
])
def test_quantity_times_price(line, fine):
    assert (wrong_total(f"| Item | Quantity | Price each | Amount |\n|---|---|---|---|\n| {line} |") == "") is fine
