# Kormi

An IT company with 14 departments of AI agents that check each other's work.

You give the company a goal. The CEO agent splits it into tasks. Each task goes to one agent, and a different agent reviews the result. Work that is not good enough goes back with feedback until the reviewer approves it.

## How a task moves

1. The CEO picks an agent for the task.
2. The agent chooses its own steps. It can use a tool, look at the result and decide what to do next, up to 12 times.
3. Code checks the hard rules: an emailed lead exists and allows contact, table totals and quantity x price are right, Python code has no syntax error, and no secret key is in the text. A source mark must belong to a passage the agent really read.
4. A different agent reviews the work with its own tools and gives a score from 1 to 10. A score of 7 or more passes.
5. Below 7, the work goes back with feedback. This can happen twice. After that, the owner decides.

Emails wait for the owner by default. The Company page has a switch that lets the agents send without asking.

## Tools

| Tool | What it does | Who has it |
|---|---|---|
| calculator | Works out sums exactly, without running code | Everyone. Agents who work with money or capacity must use it for figures, and so must whoever reviews them |
| search_memory | Finds lessons and approved work from earlier goals | Everyone |
| read_task | Reads an approved result from the same goal | Everyone |
| find_businesses | Finds real businesses on OpenStreetMap by kind and city, anywhere in the world | Lead generation and the territory manager |
| search_documents | Finds passages in the company's documents | Everyone, but management documents only open to management, HR, finance, audit and legal |
| list_leads | Searches the lead list | Sales, marketing, customer service and the CMO |
| book_summary | Adds up a month: income, spending, missing receipts, unpaid invoices, renewals, low stock | Finance, audit, the CFO, procurement, compliance and the data analyst |
| read_records | Reads the company's records | Each agent only its own tables. Pay is only open to HR managers, finance and audit |
| run_code | Runs Python in a sandbox without files, network or other programs | Software engineer, QA and the data analyst |
| read_lead | Reads one lead with the whole message | The same people |
| list_code, read_code | Read the connected GitHub repository | Software engineer, QA, IT manager, system admin, security and the CTO |
| list_candidates, read_cv | Read CVs without personal details | Recruiter and HR manager |
| remember | Saves a short lesson | The agent doing the work |

Three kinds of lessons are kept:

- what an agent notes itself. It only counts after the reviewer approves the task.
- what a reviewer asked to change. It is kept once a later version is approved.
- what the owner writes when sending work back or rejecting it. This counts at once, and the reviewer sees it too.

With every task an agent gets up to 10 of its own lessons: the owner's newest words, then the ones that share the most words with the task, then the newest. The task shows which ones it got. The match is on words and their endings, not on meaning. The Company page lists every lesson, and the owner can delete any of them. The AI model itself does not change.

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

Enter the price of a model to see what each agent costs. The Results tab on the Company page shows calls, tokens, cost, first scores and how often work was sent back. `MAX_CALLS_PER_DAY` stops everything for the day when it is reached.

## Work that starts by itself

The Routines tab has six routines, all off at first: answer new tickets, look at new leads, follow up, a weekly post, a weekly report and closing the month. You can add your own. At most `MAX_ROUTINES_PER_DAY` start in one day. What the agents make waits for you in the same way as always.

## Telegram

Make a bot with @BotFather, paste its token on the Connections tab and send the code you see to the bot. After that it sends you every decision with the exact text that would go out, and you answer with buttons. `/goal` gives the team new work and `/status` shows how it stands. Only the chat that sent the code is listened to.

## Documents

Add PDF, Word or text files on the Records page and choose who may use each one: customers, every agent, or only management. You can ask a question there, and agents search the same documents while they work. The search goes by words and needs no extra service. Every answer names the passage, and code refuses a source that was not in the search results.

Scanned PDFs have no text and are refused. Files in old Bangla fonts such as SutonnyMJ are refused too. In other Bangla PDFs about one word in ten can be misread, so use Word files for Bangla when you can.

## GitHub

Connect one repository on the Connections tab with a fine-grained token that has read and write access to Contents and Pull requests. The software engineer reads the code and proposes a change, the QA manager reviews it, and you see the change before anything reaches GitHub. After you approve, it opens a pull request on a new branch. It never writes to your main branch, `.github`, `.env` or key files.

The files an agent reads go to your AI service. The app does not run your project, so let your own tests run on the pull request.

## Hiring

Add a job with what it needs, then the CVs. The recruiter marks each requirement with yes, partly or no and quotes the CV. Code checks that the quote is really there and works out the score. Names, contact details, age, gender, religion, family and address are hidden from the agents as well as the app can find them, and "Read CV" shows what they saw. Only you invite, reject or hire. Tell applicants that you use AI for this.

## Phone calls

Open the line on the Connections tab, and people can talk to the call center agent at `/call`, in English or Bangla. It hears only the company facts and the documents marked for customers, and it cannot say a number in digits that is not in them. Every call becomes a ticket. Speaking works in Chrome, which sends the sound to Google to turn it into text. Other browsers can type.

A voice agent on a real phone number can use the same knowledge. Make a key on the Connections tab and send it as `Authorization: Bearer KEY` with JSON:

- During the call, `POST /api/calls/look` with `{"question": "How much is a website?"}` gives back what the caller may hear.
- After the call, `POST /api/calls` makes the ticket:

```
{"call_id": "123", "person": "Rina", "phone": "01700000000", "summary": "Wants a website",
 "transcript": [{"role": "agent", "message": "Hello"}, {"role": "user", "message": "I want a website"}]}
```

## Records, support and posts

- **Records** holds money, invoices, projects, staff and things such as licences. The app adds everything up itself. Agents can make invoice drafts but never change what you wrote.
- **Support** collects tickets from the contact form. Agents write the replies, and you approve them before they go out.
- **Posts** are written with a square picture. Copy them by hand, or set `PUBLISH_WEBHOOK` to send them to n8n, Make or your own server as `text` and `picture_base64`.

## Find real leads

The Leads page has an automatic search. Choose the whole world or some countries, the kinds of business and how many new leads you want in a day. It then goes from city to city by itself and collects businesses that have a phone number or email and show no website on the map. It knows 34,000 cities in 244 countries and needs no AI service. With one, the lead generation agent scores the new leads once a day.

It searches once every 30 minutes, because the map servers are shared by everyone. It stops for the day when it has enough leads, and when 200 wait for you. A lead you delete does not come back.

To search one place yourself, press "Find on the map", pick a kind of business and write a city, such as Khulna or "Leeds, United Kingdom". The lead generation agent uses the same search.

The map on the Leads page shows where everything is. A country lights up when it has leads, and every lead is a lamp: yellow waits for you, green is accepted. Click a country to add it to the search. Click a lamp to read, accept or delete the lead. Write a city, press "Go" and then "Search this area" to see its businesses as rings, click the ones you want and add them.

Close to the ground the map loads street pictures from OpenStreetMap, so its server sees which area you look at. Set `MAP_TILES` to another address, or leave it empty to load none.

Before you write to a business in another country, check its rules. Many countries limit sales emails and messages to people who did not ask for them, and some want permission first.

 What an agent finds waits on the Leads page until you accept it. The name, phone number and website always come from the map and never from the model.

The free public map servers are often busy. The automatic search then tries the same city again after 10 minutes. For a steadier search, paste the address of an Overpass server with your own key under "Use your own map server". For Bangladesh you can also load the map once and need no server:

1. Download `bangladesh-latest.osm.pbf` from https://download.geofabrik.de/asia/bangladesh.html
2. Run `pip install -r requirements-map.txt`
3. Run `python -m app.leads.map_data bangladesh-latest.osm.pbf`

After that, smaller towns work too. Map data is from OpenStreetMap contributors, under the ODbL licence. The list of cities is from GeoNames, under CC BY 4.0. The shapes of the countries are from Natural Earth.

## Test all 54 agents

```
python -m app.team.exam
```

Every agent gets one real task, such as a salary sheet or a contract line to check. Code checks the figures and facts it can check, and the reviewer model marks the rest. The exam needs an AI service. If the free limit runs out, run the same command later and it goes on from there.

`python -m app.team.exam --agent cfo` tests one agent again. `--show` prints the results. The office shows them too when you click a room.

## Put it online

`render.yaml` sets up a free Render web service. Use a Neon Postgres database for `DATABASE_URL`, because the free Render disk is wiped on every restart.

A free Render service sleeps after a while without visitors. While it sleeps, routines, Telegram and running goals wait. They need a paid service, or a computer that stays on.

## A demo for visitors

With `DEMO_FOR_VISITORS=true` the sign in page gets a "Try the demo" button. Each visitor walks into a separate invented company with canned answers. It has its own database, which is deleted after `GUEST_MINUTES` without use. Your data, keys, connections and AI services stay closed to visitors, and nothing they do leaves the app.

## What it does not do

- It finds only businesses that are on OpenStreetMap. A business without a website there may still have one, so check first.
- It does not send WhatsApp messages. It writes them and opens WhatsApp with the text ready, and you press send.
- It does not call people or make payments. It does not merge or deploy code. Posts only go out when you press Publish.
- The sandbox knows plain Python only, so code that needs packages or a database is written but not tried. The agents write these things and a person uses them.
- Agents can be wrong. Two models reviewing each other catch many mistakes, but not all of them.

## Built with

Python, FastAPI, SQLAlchemy, Pydantic Monty and plain JavaScript, with the AI service you choose. The map uses Leaflet and Leaflet.markercluster, see `app/static/map/licenses.txt`. Fonts: Anek by Ek Type (SIL Open Font License).
