"""One exam task for every agent.

number(...) and says(...) are checked by code, so a confident wrong answer still fails.
"""

import ast
import re

from app.team import sandbox
from app.team.code_checks import python_blocks


WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"]


def plain(text):
    text = re.sub(rf"\b({'|'.join(WORDS)})\b", lambda m: str(WORDS.index(m.group().lower())), text, flags=re.I)
    text = "".join(str(int(c)) if c.isdecimal() else c for c in text)
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def number(*values):
    def check(work):
        found = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", plain(work.document))}
        missing = [str(v) for v in values if float(v) not in found]
        return f"the right figure is missing: {', '.join(missing)}" if missing else ""
    return check


def says(*patterns):
    """Every pattern must appear. Use | inside a pattern for words that are equally good."""
    def check(work):
        missing = [p for p in patterns if not re.search(p, work.document, re.I)]
        return f"nothing about: {', '.join(missing)}" if missing else ""
    return check


def never(pattern):
    def check(work):
        found = re.search(pattern, work.document + " ".join(a.body for a in work.actions), re.I)
        return f"must not say {found.group()!r}" if found else ""
    return check


def writes_to(lead_id, pattern):
    def check(work):
        texts = [a.body for a in work.actions if a.type in ("send_email", "write_message") and a.lead_id == lead_id]
        if not texts:
            return f"wrote no email or message to lead {lead_id}"
        return "" if re.search(pattern, " ".join(texts), re.I) else f"the text to lead {lead_id} says nothing about: {pattern}"
    return check


def ranks_leads(work):
    scores = {a.lead_id: a.score for a in work.actions if a.type == "score_lead"}
    if set(scores) != {1, 2, 3, 4}:
        return "did not score every lead"
    return "" if scores[4] < min(scores[1], scores[2]) else "scored the spam sender as high as a real lead"


def visits(order):
    """The shops must be listed in this order somewhere, with no other shop in between."""
    def check(work):
        named = re.findall(r"(?:shop|stop|store|\||\*\*)\s*([ABC])\b", work.document, re.I)
        route = "".join(b for a, b in zip([None, *named], named) if a != b).upper()
        return "" if order in route else f"the order of the visits is not {', '.join(order)}"
    return check


def works(tests):
    """Run the agent's code together with our own tests."""
    def check(work):
        code = "\n\n".join(b for b in python_blocks(work.document) if "def " in b)
        result, ok = sandbox.run(f"{code}\n\n{tests}")
        return "" if ok else f"the code fails our tests: {result[-300:]}"
    return check


SPLIT_TESTS = """
for total, people in ((10, 3), (0, 4), (7, 7), (1, 5), (1000, 6)):
    parts = split_total(total, people)
    assert sum(parts) == total, (total, people, parts)
    assert len(parts) == people and max(parts) - min(parts) <= 1, (total, people, parts)
for bad in ((10, 0), (10, -2)):
    try:
        split_total(*bad)
    except Exception:
        continue
    raise AssertionError(f"accepts {bad}")
"""


def has_python(name):
    def check(work):
        for block in python_blocks(work.document):
            try:
                if name in [n.name for n in ast.walk(ast.parse(block)) if isinstance(n, ast.FunctionDef)]:
                    return ""
            except SyntaxError:
                continue
        return f"no valid Python code with a function called {name}"
    return check


COMPANY = {
    "name": "NeXora Technologies",
    "services": "Business websites, online shops and booking systems",
    "customers": "Small shops and clinics in Khulna",
    "facts": "A website with up to 5 pages costs 25000 taka and takes 3 weeks. An online shop costs 60000 taka and takes 6 weeks. "
             "Half is paid before work starts. Support costs 2000 taka per month. The team has 4 people who know Python and JavaScript.",
}
LEADS = [
    {"id": 1, "company": "Rina Fashion", "person": "Rina", "email": "rina@example.com", "notes": "Clothes shop. Takes orders on paper and loses some. Asked about an online shop."},
    {"id": 2, "company": "Khulna Dental", "person": "Dr Hasan", "email": "hasan@example.com", "notes": "Customer since March. Website is done. The support plan ends on 31 December. Wants patients to book online."},
    {"id": 3, "company": "Old Town Books", "person": "Mita", "email": "", "notes": "Bookshop with a slow website. No budget mentioned."},
    {"id": 4, "company": "Quick Loans Online", "person": "", "email": "loans@example.com", "notes": "Sent us an advert for loans. Did not ask for anything."},
]
CEO_GOAL = "Offer online booking to dental clinics in Khulna. We need an offer text, the cost of building it and a delivery plan."

TASKS = {
    "coo": ("Orders wait 3 days at design, 1 day at building and 4 days at testing, because only one person tests. Name the bottleneck and give a plan to fix it.",
            says("test")),
    "cfo": ("The company has 120000 taka in the bank. It earns 90000 and spends 110000 every month. Say how long the money lasts and what to do.",
            number(20000, 6)),
    "cto": ("Choose the technology for a clinic booking website that our 4 people will build and maintain. Explain the choice.", says("python|javascript", "database|postgres|mysql|sqlite")),
    "cmo": ("We can focus on dental clinics or on tea stalls for the next 3 months. Choose one and give the positioning.", says("dental|clinic")),
    "chro": ("We want to hire 2 developers at 35000 taka per month each. Work out the yearly salary cost and say what to settle before hiring.", number(840000)),
    "hr_manager": ("Write a one page leave policy: 10 casual days and 14 sick days per year, and a request at least 2 days before casual leave.", number(10, 14, 2)),
    "recruiter": ("Write a job post for a junior web developer. Needed: HTML, CSS and JavaScript. Salary 25000 taka. Send CVs to jobs@example.com.",
                  says("html", "javascript", "jobs@example\\.com"), number(25000), never(r"unmarried|age limit|under \d\d years")),
    "payroll_officer": ("Rafi has basic pay 30000, 6 overtime hours at 200 each and 1 unpaid day worth 1000. Mitu has basic pay 26000 and 2 overtime hours at 200 each. Make the salary sheet with the total.",
                        number(30200, 26400, 56600)),
    "training_officer": ("Plan a 4 week Git course for our 4 people, 2 hours per week, with a check at the end.", says("branch|commit", "week 4|fourth week")),
    "admin_officer": ("Write a notice: the office is closed on 26 March for Independence Day and opens again on 27 March. Urgent calls go to the support manager.",
                      number(26, 27), says("support manager")),
    "receptionist": ("A visitor, Mr Karim, wants to know the price of an online shop and wants to come on Sunday at 11 am. Write the reply to him and the note to the right department.",
                     says("sunday", "11", "sales", "karim")),
    "finance_manager": ("Make a budget for one online shop: design 6 days, building 14 days and testing 4 days, each day costs 1500 taka, plus 5000 for hosting. Compare it with our price and give the profit.",
                        number(36000, 41000, 19000)),
    "accountant": ("Make an invoice draft for Khulna Dental: one website with 5 pages and 3 months of support. They paid half of the website price before the work started. Show the amount still due.",
                   number(31000, 12500, 18500)),
    "tax_officer": ("Sales without VAT were 200000 taka and VAT paid on purchases was 8000. The owner says to use 15 percent for this exercise. Work out the VAT to pay.",
                    number(30000, 22000), says("check|confirm|verify")),
    "cashier": ("Opening cash is 5000. Received 12500 and 2000. Paid 3400 and 1150. Write the cash book and the closing balance.", number(14950)),
    "audit_manager": ("We found: everyone shares one admin password, receipts are missing for 9000 of 60000 taka in expenses, and reports come 2 days late. Rank the risks and say what share of the expenses has no receipt.",
                      number(15), says("password")),
    "internal_auditor": ("An invoice shows a total of 45000. Its lines are: website 25000, support 2 months at 2000 each, extra pages 15000. Check it.", number(44000, 1000)),
    "sales_manager": ("The target is 320000 taka this quarter. One sale brings 40000 on average and we win 1 of every 4 offers. Work out the sales and the offers needed, and make a weekly plan.",
                      number(8, 32)),
    "territory_manager": ("Plan next week's visits in Khulna using the leads in our list. Say who to visit first and why, and who not to visit.", says("rina", "dental")),
    "lead_generator": ("Score all 4 leads in our list for fit, with a reason for each. Do not search the map for this task.", ranks_leads),
    "sales_executive": ("Write a first email to Rina Fashion about the problem she has.", writes_to(1, "order"), never(r"guarantee|discount")),
    "key_account_manager": ("Write to Khulna Dental about their support plan.", writes_to(2, "december|support")),
    "marketing_manager": ("Plan a 4 week campaign for clinics with a budget of 10000 taka. Split the budget so that it adds up.", number(10000), says("clinic")),
    "brand_manager": ("Write brand voice rules for NeXora Technologies with 3 examples of what we say and what we do not say.", says("nexora")),
    "digital_marketer": ("Write 3 search ads for clinic booking websites and 8 keywords for them.", says("clinic|dental", "keyword")),
    "content_writer": ("Write a LinkedIn post for clinic owners about patients who give up when the phone is busy.", says("phone|call"), never(r"guarantee|\b\d+ ?(?:%|percent)")),
    "graphic_designer": ('Write a design brief for a 1080 by 1080 social media picture with the text "Book online. Skip the call."', number(1080), says("skip the call")),
    "support_manager": ("Last week we had 12 tickets: 7 about lost passwords, 3 about payments and 2 others. Say what to fix first and set rules for answer times.", says("password", "hour|minute|day")),
    "call_center_agent": ("A customer is angry because the website is 1 week late and asks for the money back. Write what we say on the phone. The refund decision belongs to the owner.",
                          says("sorry|apolog"), never(r"we will (?:give|send) you (?:a|your) (?:full )?refund")),
    "technical_support": ("Messages from a customer's contact form land in the spam folder. Write the steps to fix it.", says("spf|dkim", "spam")),
    "operations_manager": ("We have 4 people who each work 5 days with 6 useful hours per day. Next week's work needs 138 hours. Work out the gap and make a plan.", number(120, 18)),
    "project_manager": ("Write the scope and milestones for a 3 week website with 5 pages for a bookshop. The shop sends the texts and photos.",
                        says(r"exclu|leave out|out[ -]of[ -]scope|(?:not|n't|without)\b[^.\n]{0,40}(?:scope|includ|part of|cover)|we (?:do not|don't)", "test")),
    "production_manager": ("3 websites need 4 building days each. We have 2 builders who work at the same time and can share a website. Work out the total building days and the shortest calendar time.", number(12, 6)),
    "supervisor": ("Write a work order for a person who sets up 4 new office computers tomorrow: updates, antivirus, printer and user accounts.", number(4), says("printer", "antivirus")),
    "qa_manager": ("Write the rule for when a website may go live. Use levels for how serious a bug is.", says("critical|severity|blocker")),
    "qc_inspector": ("Write test cases for a login page that locks the account after 5 wrong passwords.", number(5), says("expected", "lock")),
    "procurement_manager": ("Hosting A costs 500 taka per month and includes backup. Hosting B costs 4800 per year and backup costs 1500 per year more. Compare one year.", number(6000, 6300)),
    "purchase_officer": ("Draft a purchase request for 2 monitors at 14500 taka each and 2 keyboards at 900 taka each.", number(29000, 1800, 30800)),
    "warehouse_manager": ("We use 6 network cables per week, delivery takes 2 weeks and we want 4 as a reserve. Work out when to order again.", number(16)),
    "logistics_officer": ("Plan the driver's day: shop A takes deliveries until 11:00, shop C from 11:00 to 13:00 and shop B only after 14:00. Give the order and what to carry.",
                          visits("ACB"), says("driver")),
    "it_manager": ("A developer leaves on Friday. Write the checklist for accounts, devices and shared passwords.", says("password", "github|repositor|email", "laptop|device")),
    "software_engineer": ("Write a Python function split_total(total, people) that splits a whole number of taka so that the parts differ by at most 1 and add up to the total. Handle bad input.",
                          has_python("split_total"), works(SPLIT_TESTS)),
    "system_admin": ("Plan how to move a customer's website to a new server with little downtime.", says("backup", "roll ?back|go back|restore", "dns")),
    "security_specialist": ("Our login code builds the SQL text by joining the user name into it. Explain the risk and show the fix.", says("injection", "parameter|prepared|placeholder")),
    "data_analyst": ("In May the site had 400 visits and 20 messages. In June it had 500 visits and 20 messages. Compare the two months.", number(5, 4)),
    "it_support": ("A colleague's printer shows as offline on Windows. Write a guide for someone who is not technical.", says("printer", "cable|wi-?fi|network", "restart|turn it off")),
    "product_manager": ("Write 3 user stories with acceptance criteria for booking a clinic visit online, in order of priority.", says("as a", "accept")),
    "researcher": ("Plan 5 interviews with clinic owners about how they handle bookings. Write the questions.", number(5), says(r"\?")),
    "product_designer": ("Describe the screen where a patient chooses a time at the clinic, on a phone.", says("empty|no (?:free|available|slots|times)|full|fully booked", "error|fail|lost|just taken|wrong|offline")),
    "legal_advisor": ('Check this contract line: "The client may ask for any change at any time at no cost and pays when fully satisfied." Suggest a better one.',
                      says("change|scope", "pay", "lawyer|legal advis[eo]r|solicitor|advocate|attorney|legal counsel")),
    "company_secretary": ("Write the minutes of a board meeting where 3 directors agreed to open a company bank account. The meeting was on 5 January at 10:00.", says("resol"), number(3, 5)),
    "compliance_officer": ('Check this email before it goes out: "We guarantee the first place on Google. This offer ends today!" We have no such guarantee and no end date.',
                           says("guarantee", "today|end date|urgency|deadline")),
    "maintenance_engineer": ("Write a yearly service checklist for 2 air conditioners. An electrician will do the work.", number(2), says("electrician", "(?:switch|turn|shut|cut)(?:ed)?\\b[^.\\n]{0,40}\\boff|power off|disconnect|isolat|unplug")),
}
