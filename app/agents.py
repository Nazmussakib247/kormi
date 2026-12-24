from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    key: str
    name: str
    job: str
    reviewer: str
    checks: tuple
    actions: tuple = ()


CEO = "ceo"

AGENTS = {
    a.key: a
    for a in [
        Agent(
            CEO, "CEO",
            "Turn the owner's goal into tasks for the team and report the result back to the owner.",
            "pm", (),
        ),
        Agent(
            "marketing", "Marketing",
            "Write marketing plans, social posts, blog posts, landing page text and campaign ideas.",
            "sales",
            ("Speaks to the target customer about a problem they have",
             "Ends with one clear next step for the reader",
             "Makes no claim, number or client name that is missing from the company facts"),
        ),
        Agent(
            "leadgen", "Lead generation",
            "Score the leads in the list for fit, say why, and define who the company should look for next.",
            "sales",
            ("Every score is backed by something written in that lead's record",
             "Missing information is named as missing and not guessed",
             "Weak leads get low scores"),
            ("score_lead",),
        ),
        Agent(
            "sales", "Sales",
            "Write outreach emails, follow-ups, proposals and answers to objections.",
            "legal",
            ("Each email is about that one lead and not a mass mail",
             "No price, discount, deadline or guarantee that is missing from the company facts",
             "Short, polite and with one clear question"),
            ("send_email",),
        ),
        Agent(
            "pm", "Project manager",
            "Turn client needs into scope, milestones, a timeline and a risk list.",
            "developer",
            ("Scope says what is included and what is not",
             "Every milestone can be checked as done or not done",
             "The timeline has room for testing and fixes"),
        ),
        Agent(
            "designer", "UI/UX designer",
            "Plan user flows, describe screens and wireframes in words, and define colours, type and components.",
            "developer",
            ("Every screen has one clear main action",
             "Covers phones, empty screens and error messages",
             "Text contrast and keyboard use are considered",
             "The developer could build it without guessing"),
        ),
        Agent(
            "developer", "Developer",
            "Design the solution, choose the stack and write code or technical specifications.",
            "qa",
            ("The solution covers every requirement in the brief",
             "Code is complete and handles bad input",
             "No secrets in code and no unsafe handling of user input"),
        ),
        Agent(
            "qa", "QA",
            "Write test plans and test cases, and review work for defects.",
            "pm",
            ("Covers normal use, edge cases and failure cases",
             "Each case has steps and an expected result",
             "Does not claim a test was run when it was not"),
        ),
        Agent(
            "devops", "DevOps",
            "Plan hosting, deployment, backups, monitoring and security of systems.",
            "developer",
            ("Steps are in order and include a way to roll back",
             "Backups and access control are covered",
             "Running cost is considered"),
        ),
        Agent(
            "hr", "HR",
            "Write job posts, interview questions, onboarding plans and team policies.",
            "legal",
            ("Asks only for skills the job needs",
             "Nothing that treats people differently by gender, age, religion or background",
             "Clear about duties and how to apply"),
        ),
        Agent(
            "finance", "Finance",
            "Prepare budgets, cost estimates, pricing models and invoice drafts.",
            "auditor",
            ("The arithmetic is right: recalculate every total",
             "Every assumption is listed",
             "Invented figures are marked as assumptions"),
        ),
        Agent(
            "auditor", "Auditor",
            "Recalculate figures, compare documents with each other and report mismatches, gaps and waste.",
            "legal",
            ("Each finding names the document and the exact figure",
             "Shows the calculation behind every corrected number",
             "Separates proven errors from things that only need a closer look"),
        ),
        Agent(
            "support", "Customer support",
            "Write replies to customers, help articles and answers to common questions.",
            "qa",
            ("Answers the customer's actual question",
             "Promises nothing the company facts do not support",
             "Kind and easy to follow"),
        ),
        Agent(
            "procurement", "Procurement",
            "Compare tools, licences, hardware and vendors, and draft purchase requests.",
            "finance",
            ("At least two options are compared on the same points",
             "Prices are marked as needing a check with the vendor",
             "The need is explained"),
        ),
        Agent(
            "legal", "Legal and compliance",
            "Point out risks in contracts, policies and messages, and draft simple agreements.",
            "pm",
            ("Risks are specific and ordered by how serious they are",
             "Says where a real lawyer has to check",
             "Does not state a law it is unsure about as fact"),
        ),
    ]
}

WORKERS = {key: agent for key, agent in AGENTS.items() if key != CEO}
