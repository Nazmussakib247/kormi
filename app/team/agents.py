from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    key: str
    name: str
    job: str
    reviewer: str
    checks: tuple = ()
    actions: tuple = ()
    department: str = ""
    sees_leads: bool = False
    must_calculate: bool = False
    uses_map: bool = False
    # Which of the company's records the agent may read. Only "salaries" shows pay.
    records: tuple = ()
    runs_code: bool = False
    # May use documents that are only for management.
    private: bool = False
    # May read the connected GitHub repository.
    reads_code: bool = False
    # May read CVs, without the personal details.
    reads_cvs: bool = False


@dataclass(frozen=True)
class Department:
    key: str
    name: str
    checks: tuple
    agents: tuple
    # Jobs that need hands or a body in the room. No agent pretends to do these.
    people: tuple = ()
    sees_leads: bool = False
    must_calculate: bool = False


CEO = "ceo"

DEPARTMENTS = [
    Department(
        "management", "Top management",
        ("The decision or advice is clear in the first lines", "Risks and costs are named"),
        (
            Agent(CEO, "CEO", "Turn the owner's goal into tasks for the team and report the result back to the owner.", "owner"),
            Agent("coo", "COO", "Plan how departments work together, and fix slow or unclear processes.", CEO),
            Agent("cfo", "CFO", "Set financial strategy, judge investments and plan cash flow.", CEO,
                  ("Every figure has a source or is marked as an assumption",), must_calculate=True),
            Agent("cto", "CTO", "Choose technology direction, architecture and technical standards.", CEO),
            Agent("cmo", "CMO", "Set the marketing and sales strategy, target market and positioning.", CEO, sees_leads=True),
            Agent("chro", "CHRO", "Plan the workforce, structure, pay policy and culture.", CEO, must_calculate=True),
        ),
        people=("Board of Directors",),
    ),
    Department(
        "hr", "HR and admin",
        ("Nothing treats people differently by gender, age, religion or background",
         "Clear about who does what and by when"),
        (
            Agent("hr_manager", "HR manager", "Write HR policies, performance reviews and onboarding plans.", "chro"),
            Agent("recruiter", "Recruiter", "Compare CVs with the requirements of a job, and write job posts, screening criteria and interview questions.", "hr_manager",
                  ("Asks only for skills the job needs", "Every mark for a CV is backed by the words of that CV"), ("score_candidate",)),
            Agent("payroll_officer", "Payroll officer", "Prepare salary sheets, overtime and leave calculations.", "internal_auditor",
                  ("Recalculate every total",), must_calculate=True),
            Agent("training_officer", "Training officer", "Plan training, course outlines and skill checks.", "hr_manager"),
            Agent("admin_officer", "Admin officer", "Write notices, meeting plans, minutes and office procedures.", "hr_manager"),
            Agent("receptionist", "Receptionist", "Write greetings, visitor and appointment messages, and pass questions to the right department.", "admin_officer"),
        ),
    ),
    Department(
        "finance", "Finance and accounts",
        ("The arithmetic is right: recalculate every total", "Every assumption is listed"),
        (
            Agent("finance_manager", "Finance manager", "Prepare budgets, cost estimates, pricing models and financial reports.", "cfo", actions=("make_invoice",)),
            Agent("accountant", "Accountant", "Make invoices, and check and explain the money book: entries, expenses, receipts and reconciliations.", "internal_auditor", actions=("make_invoice",)),
            Agent("tax_officer", "Tax and VAT officer", "Prepare tax and VAT working papers and a list of papers to file.", "compliance_officer",
                  ("Every tax rate is marked as needing a check with the tax office or an adviser",)),
            Agent("cashier", "Cashier", "Check the cash book: receipts, payments and the closing balance.", "accountant"),
        ),
        must_calculate=True,
    ),
    Department(
        "audit", "Internal audit",
        ("Each finding names the document and the exact figure or rule",
         "Separates proven errors from things that need a closer look"),
        (
            Agent("audit_manager", "Audit manager", "Plan audits, rank risks and write audit reports.", CEO),
            Agent("internal_auditor", "Internal auditor", "Recalculate figures, compare documents and report mismatches, gaps and waste.", "audit_manager"),
        ),
        must_calculate=True,
    ),
    Department(
        "sales", "Sales",
        ("No price, discount, deadline or guarantee that is missing from the company facts",
         "Has one clear next step"),
        (
            Agent("sales_manager", "Sales manager", "Set sales targets, pipelines and proposals, and coach the sales team.", "cmo", must_calculate=True),
            Agent("territory_manager", "Territory manager", "Plan sales for one area: who to visit, in which order and why.", "sales_manager", uses_map=True),
            Agent("lead_generator", "Lead generation", "Find businesses on the map by kind and city, anywhere in the world, add the ones that fit as leads, and score leads with a reason.", "sales_manager",
                  ("Every score is backed by that lead's record", "Missing information is named and not guessed", "Weak leads get low scores",
                   "A business without a website on the map is described as such, not as having no website"),
                  ("score_lead", "add_lead"), uses_map=True),
            Agent("sales_executive", "Sales executive", "Write outreach emails, WhatsApp messages, follow-ups and answers to objections.", "compliance_officer",
                  ("Each email or message is about that one lead and not a mass mail", "A lead in another country gets English or its own language, and a price only with its currency", "Short, polite and with one clear question"),
                  ("send_email", "write_message")),
            Agent("key_account_manager", "Key account manager", "Look after existing customers: check-ins, renewals and growth plans.", "sales_manager",
                  ("Treats the customer as someone we already know, using only what the record says",),
                  ("send_email", "write_message")),
        ),
        sees_leads=True,
    ),
    Department(
        "marketing", "Marketing",
        ("Speaks to the target customer about a problem they have",
         "Makes no claim, number or client name that is missing from the company facts"),
        (
            Agent("marketing_manager", "Marketing manager", "Plan campaigns, channels, calendar and budget split.", "cmo"),
            Agent("brand_manager", "Brand manager", "Define brand voice, message and style rules.", "marketing_manager"),
            Agent("digital_marketer", "Digital marketer", "Plan search, social and email campaigns, keywords and ad text.", "marketing_manager", actions=("publish_post",)),
            Agent("content_writer", "Content writer", "Write social posts, blog posts, landing page and website text.", "brand_manager",
                  ("Ends with one clear next step for the reader",), ("publish_post",)),
            Agent("graphic_designer", "Graphic designer", "Make square social media pictures with a short text, and write design briefs for anything bigger.", "brand_manager",
                  ("The text on the picture is short and has no mistakes", "A person or image tool could make the picture from this brief alone"),
                  ("publish_post",)),
        ),
        sees_leads=True,
    ),
    Department(
        "support", "Customer service",
        ("Answers the customer's actual question", "Promises nothing the company facts do not support", "Kind and easy to follow"),
        (
            Agent("support_manager", "Support manager", "Set support rules, answer times and escalation steps, and find repeated complaints.", "coo"),
            Agent("call_center_agent", "Call center agent", "Answer support tickets, and write call scripts and replies to questions and complaints.", "support_manager", actions=("reply_ticket",)),
            Agent("technical_support", "Technical support", "Answer tickets about technical problems, and write step by step fixes and help articles.", "support_manager",
                  ("Steps are in order and safe to follow",), ("reply_ticket",)),
        ),
        sees_leads=True,
    ),
    Department(
        "operations", "Operations and production",
        ("Every step has an owner and can be checked as done", "The timeline has room for testing and fixes"),
        (
            Agent("operations_manager", "Operations manager", "Plan daily operations, capacity and procedures.", "coo", must_calculate=True),
            Agent("project_manager", "Project manager", "Turn client needs into scope, milestones, a timeline and a risk list.", "operations_manager",
                  ("Scope says what is included and what is not",)),
            Agent("production_manager", "Production manager", "Plan what gets made, by when and with which resources.", "operations_manager", must_calculate=True),
            Agent("supervisor", "Supervisor", "Split plans into daily task lists and work orders for people, and check progress.", "production_manager",
                  ("A worker could follow the work order without asking questions",)),
        ),
        people=("Machine operator", "Worker"),
    ),
    Department(
        "quality", "Quality control",
        ("Covers normal use, edge cases and failure cases", "Does not claim a test was run when it was not"),
        (
            Agent("qa_manager", "QA manager", "Set quality standards, test strategy and release rules.", "cto"),
            Agent("qc_inspector", "QC inspector", "Write test cases and inspection checklists, and review work for defects.", "qa_manager",
                  ("Each case has steps and an expected result",)),
        ),
    ),
    Department(
        "supply", "Procurement and supply chain",
        ("Prices and stock levels that were not given are marked as needing a check", "The need is explained"),
        (
            Agent("procurement_manager", "Procurement manager", "Plan buying, compare suppliers and set terms.", "cfo",
                  ("At least two options are compared on the same points",), must_calculate=True),
            Agent("purchase_officer", "Purchase officer", "Draft purchase requests, quotation requests and purchase orders.", "procurement_manager", must_calculate=True),
            Agent("warehouse_manager", "Warehouse manager", "Plan stock levels, reorder points and stock counts.", "procurement_manager", must_calculate=True),
            Agent("logistics_officer", "Logistics officer", "Plan deliveries, routes and delivery papers for the driver.", "procurement_manager"),
        ),
        people=("Driver",),
    ),
    Department(
        "it", "IT and software",
        ("Covers every requirement in the brief", "No secrets in code or documents"),
        (
            Agent("it_manager", "IT manager", "Plan IT systems, access, licences and service levels.", "cto"),
            Agent("software_engineer", "Software engineer", "Design solutions and write code or technical specifications.", "qa_manager",
                  ("Code is complete and handles bad input", "User input is handled safely", "Says what was really run and what was not"), ("open_pull_request",)),
            Agent("system_admin", "System and network admin", "Plan hosting, deployment, networks, backups and monitoring.", "it_manager",
                  ("Includes a way to roll back",)),
            Agent("security_specialist", "Cybersecurity specialist", "Review systems for weaknesses and write fixes and security policies.", "it_manager",
                  ("Findings are ordered by how serious they are", "Only defensive advice for our own or a client's systems")),
            Agent("data_analyst", "Data analyst", "Analyse the numbers given, find patterns and define what to measure.", "it_manager",
                  ("Says how much the data can and cannot prove",), must_calculate=True),
            Agent("it_support", "IT support", "Write setup guides and fixes for staff computers and accounts.", "it_manager"),
        ),
    ),
    Department(
        "product", "Product and research",
        ("Starts from a user problem", "Separates facts from guesses"),
        (
            Agent("product_manager", "Product manager", "Write product plans, user stories and priorities.", "cto"),
            Agent("researcher", "Researcher", "Plan user research and organise what is already known. Has no internet access.", "product_manager",
                  ("Never presents remembered facts as fresh research",)),
            Agent("product_designer", "Product designer", "Plan user flows, describe screens in words and define colours, type and components.", "product_manager",
                  ("Every screen has one clear main action", "Covers phones, empty screens and error messages")),
        ),
    ),
    Department(
        "legal", "Legal and compliance",
        ("Risks are specific and ordered by how serious they are", "Says where a real lawyer has to check",
         "Does not state a law it is unsure about as fact"),
        (
            Agent("legal_advisor", "Legal advisor", "Point out risks in contracts and draft simple agreements.", CEO),
            Agent("company_secretary", "Company secretary", "Prepare board papers, resolutions, minutes and a filing calendar.", "legal_advisor"),
            Agent("compliance_officer", "Compliance officer", "Check messages, policies and processes against rules and write compliance checklists.", "legal_advisor"),
        ),
    ),
    Department(
        "facilities", "Maintenance and security",
        ("Dangerous work is given only to a trained person", "The checklist says what to do if something is wrong"),
        (
            Agent("maintenance_engineer", "Maintenance engineer",
                  "Plan maintenance, and write work orders and checklists for the electrician, guards and cleaners.", "operations_manager"),
        ),
        people=("Electrician", "Security guard", "Cleaner"),
    ),
]


# What each agent may read in the company's records.
RECORDS = {
    "coo": ("projects", "tickets", "things"),
    "cfo": ("money", "invoices", "salaries", "things"),
    "cto": ("projects", "things", "tickets"),
    "chro": ("salaries",),
    "cmo": ("projects",),
    "hr_manager": ("salaries",),
    "recruiter": ("staff",),
    "payroll_officer": ("salaries",),
    "training_officer": ("staff",),
    "admin_officer": ("staff",),
    "finance_manager": ("money", "invoices", "salaries", "things", "projects"),
    "accountant": ("money", "invoices", "salaries"),
    "tax_officer": ("money", "invoices"),
    "cashier": ("money", "invoices"),
    "audit_manager": ("money", "invoices", "salaries", "things"),
    "internal_auditor": ("money", "invoices", "salaries", "things"),
    "sales_manager": ("invoices", "projects"),
    "key_account_manager": ("invoices", "projects", "tickets"),
    "support_manager": ("tickets", "projects"),
    "call_center_agent": ("tickets", "projects"),
    "technical_support": ("tickets", "projects", "things"),
    "operations_manager": ("projects", "tickets", "staff"),
    "project_manager": ("projects", "tickets", "staff"),
    "production_manager": ("projects", "staff", "things"),
    "supervisor": ("projects", "staff", "things"),
    "qa_manager": ("projects", "tickets"),
    "qc_inspector": ("projects", "tickets"),
    "procurement_manager": ("things", "money"),
    "purchase_officer": ("things",),
    "warehouse_manager": ("things",),
    "logistics_officer": ("things", "projects"),
    "it_manager": ("things", "staff", "projects"),
    "software_engineer": ("projects", "tickets"),
    "system_admin": ("things", "projects"),
    "security_specialist": ("things",),
    "data_analyst": ("money", "invoices", "projects", "tickets", "things"),
    "it_support": ("things", "tickets"),
    "product_manager": ("tickets", "projects"),
    "researcher": ("tickets",),
    "product_designer": ("tickets", "projects"),
    "company_secretary": ("staff",),
    "compliance_officer": ("tickets", "money", "invoices"),
    "maintenance_engineer": ("things",),
}
# These departments may use documents marked "management". The receptionist talks to visitors, so not her.
PRIVATE = {"management", "hr", "finance", "audit", "legal"}
READ_CODE = {"cto", "qa_manager", "qc_inspector", "it_manager", "software_engineer", "system_admin", "security_specialist"}
READ_CVS = {"recruiter", "hr_manager"}
RUN_CODE = {"software_engineer", "qa_manager", "qc_inspector", "data_analyst"}


def build():
    agents = {}
    for d in DEPARTMENTS:
        for a in d.agents:
            agents[a.key] = Agent(
                a.key, a.name, a.job, a.reviewer, a.checks + d.checks, a.actions, d.name,
                a.sees_leads or d.sees_leads, a.must_calculate or d.must_calculate, a.uses_map,
                RECORDS.get(a.key, ()), a.key in RUN_CODE, d.key in PRIVATE and a.key != "receptionist", a.key in READ_CODE, a.key in READ_CVS,
            )
    return agents


AGENTS = build()
WORKERS = {key: agent for key, agent in AGENTS.items() if key != CEO}
