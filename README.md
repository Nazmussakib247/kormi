# Kormi

An IT company with 14 departments of AI agents that check each other's work.

You give the company a goal. The CEO agent splits it into tasks. Each task goes to one agent, and a different agent reviews the result. Work that is not good enough goes back with feedback until the reviewer approves it.

## How a task moves

1. The CEO picks an agent for the task.
2. The agent chooses its own steps. It can use a tool, look at the result and decide what to do next, up to 7 times.
3. Code checks the hard rules, for example that an emailed lead exists and allows contact.
4. A different agent reviews the work with its own tools and gives a score from 1 to 10. A score of 7 or more passes.
5. Below 7, the work goes back with feedback. This can happen twice. After that, the owner decides.

Emails wait for the owner by default. The Company page has a switch that lets the agents send without asking.

## Tools

| Tool | What it does | Who has it |
|---|---|---|
| calculator | Works out sums exactly, without running code | Everyone. Finance, audit, payroll, the CFO and the data analyst must use it for figures |
| search_memory | Finds lessons and approved work from earlier goals | Everyone |
| read_task | Reads an approved result from the same goal | Everyone |
| list_leads | Searches the lead list | Sales, marketing, customer service and the CMO |
| remember | Saves a short lesson | The agent doing the work |

A lesson only counts after the reviewer approves the task. What the owner writes when sending work back is remembered too. The Company page lists every lesson, and the owner can delete any of them.

## Departments

The last column lists jobs that need a person. No agent pretends to do them. An agent can only write the work order.

| Department | Agents | People |
|---|---|---|
| Top management | CEO, COO, CFO, CTO, CMO, CHRO | Board of Directors |
| HR and admin | HR manager, Recruiter, Payroll officer, Training officer, Admin officer, Receptionist | |
| Finance and accounts | Finance manager, Accountant, Tax and VAT officer, Cashier | |
| Internal audit | Audit manager, Internal auditor | |
| Sales | Sales manager, Territory manager, Lead generation, Sales executive, Key account manager | |
| Marketing | Marketing manager, Brand manager, Digital marketer, Content writer, Graphic designer | |
| Customer service | Support manager, Call center agent, Technical support | |
| Operations and production | Operations manager, Project manager, Production manager, Supervisor | Machine operator, Worker |
| Quality control | QA manager, QC inspector | |
| Procurement and supply chain | Procurement manager, Purchase officer, Warehouse manager, Logistics officer | Driver |
| IT and software | IT manager, Software engineer, System and network admin, Cybersecurity specialist, Data analyst, IT support | |
| Product and research | Product manager, Researcher, Product designer | |
| Legal and compliance | Legal advisor, Company secretary, Compliance officer | |
| Maintenance and security | Maintenance engineer | Electrician, Security guard, Cleaner |

A manager normally reviews the staff. Money goes to audit and outgoing sales emails go to compliance. Click a room in the office to see who works there and who checks them. To change the team, edit `app/agents.py`.

## Run it

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env             # Windows: copy .env.example .env
python run.py
```

Set `OWNER_PASSWORD` in `.env` first, then open http://localhost:8000. Without an API key the app runs in demo mode, where every answer is canned.

Run the tests with `python -m pytest`.

## Put it online

`render.yaml` sets up a free Render web service. Use a Neon Postgres database for `DATABASE_URL`, because the free Render disk is wiped on every restart.

## What it does not do

- It does not search the internet for leads. Leads come from the public form at `/contact`, from a CSV file, or from what you type in.
- It does not post to social media, make phone calls or payments, or run and deploy code. The agents write these things and a person uses them.
- Agents can be wrong. Two models reviewing each other catch many mistakes, but not all of them.

## Built with

Python, FastAPI, SQLAlchemy, Gemini, Groq, and plain JavaScript. Fonts: Anek by Ek Type (SIL Open Font License).
