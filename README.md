# Kormi

An IT company with 14 departments of AI agents that check each other's work.

You give the company a goal. The CEO agent splits it into tasks. Each task goes to one agent, and a different agent reviews the result. Work that is not good enough goes back with feedback until the reviewer approves it.

## How a task moves

1. The CEO picks an agent for the task.
2. The agent chooses its own steps. It can use a tool, look at the result and decide what to do next, up to 7 times.
3. Code checks the hard rules: an emailed lead exists and allows contact, table totals and quantity x price are right, Python code has no syntax error, and no secret key is in the text.
4. A different agent reviews the work with its own tools and gives a score from 1 to 10. A score of 7 or more passes.
5. Below 7, the work goes back with feedback. This can happen twice. After that, the owner decides.

Emails wait for the owner by default. The Company page has a switch that lets the agents send without asking.

## Tools

| Tool | What it does | Who has it |
|---|---|---|
| calculator | Works out sums exactly, without running code | Everyone. Agents who work with money or capacity must use it for figures, and so must whoever reviews them |
| search_memory | Finds lessons and approved work from earlier goals | Everyone |
| read_task | Reads an approved result from the same goal | Everyone |
| find_businesses | Finds real businesses on OpenStreetMap by kind and town | Lead generation and the territory manager |
| list_leads | Searches the lead list | Sales, marketing, customer service and the CMO |
| book_summary | Adds up a month: income, spending, missing receipts, unpaid invoices, renewals, low stock | Finance, audit, the CFO, procurement, compliance and the data analyst |
| read_records | Reads the company's records | Each agent only its own tables. Pay is only open to HR managers, finance and audit |
| run_code | Runs Python in a sandbox without files, network or other programs | Software engineer, QA and the data analyst |
| read_lead | Reads one lead with the whole message | The same people |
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

Set `OWNER_PASSWORD` in `.env` first, then open http://localhost:8000. Without an AI service the app runs in demo mode, where every answer is canned.

Run the tests with `python -m pytest`. `tests/departments` has one file for each of the 14 departments and takes every agent through its whole job. These tests use prepared answers, so they check the app and not the AI model.

## AI services

Open the Company page and press "Add AI service". It knows Gemini, Groq, OpenRouter, OpenAI, Claude, DeepSeek, Mistral, Cerebras, Together AI and Ollama, and takes any other service that copies the OpenAI format. Load the list of models, pick one and press Test.

With two or more services, one works and another reviews. When one fails or its limit is used up, the next takes over. Keys are saved encrypted with `SECRET_KEY` and are never shown again.

## Records, support and posts

- **Records** holds money, invoices, projects, staff and things such as licences. The app adds everything up itself. Agents can make invoice drafts but never change what you wrote.
- **Support** collects tickets from the contact form. Agents write the replies, and you approve them before they go out.
- **Posts** are written with a square picture. Copy them by hand, or set `PUBLISH_WEBHOOK` to send them to n8n, Make or your own server as `text` and `picture_base64`.

## Find real leads

On the Leads page, press "Find on the map", pick a kind of business and a district. The lead generation agent uses the same search. What an agent finds waits on the Leads page until you accept it. The name, phone number and website always come from the map and never from the model.

The free public map servers are often busy. To search without them, load the map of Bangladesh once:

1. Download `bangladesh-latest.osm.pbf` from https://download.geofabrik.de/asia/bangladesh.html
2. Run `pip install -r requirements-map.txt`
3. Run `python -m app.map_data bangladesh-latest.osm.pbf`

After that, smaller towns work too. Map data is from OpenStreetMap contributors, under the ODbL licence.

## Test all 54 agents

```
python -m app.exam
```

Every agent gets one real task, such as a salary sheet or a contract line to check. Code checks the figures and facts it can check, and the reviewer model marks the rest. The exam needs an AI service. If the free limit runs out, run the same command later and it goes on from there.

`python -m app.exam --agent cfo` tests one agent again. `--show` prints the results. The office shows them too when you click a room.

## Put it online

`render.yaml` sets up a free Render web service. Use a Neon Postgres database for `DATABASE_URL`, because the free Render disk is wiped on every restart.

## What it does not do

- It finds only businesses that are on OpenStreetMap. A business without a website there may still have one, so check first.
- It does not send WhatsApp messages. It writes them and opens WhatsApp with the text ready, and you press send.
- It does not make phone calls or payments, or deploy code. Posts only go out when you press Publish.
- The sandbox knows plain Python only, so code that needs packages or a database is written but not tried. The agents write these things and a person uses them.
- Agents can be wrong. Two models reviewing each other catch many mistakes, but not all of them.

## Built with

Python, FastAPI, SQLAlchemy, Pydantic Monty and plain JavaScript, with the AI service you choose. Fonts: Anek by Ek Type (SIL Open Font License).
