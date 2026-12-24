# Kormi

A small IT company run by AI agents, where every piece of work is checked by a second agent before it counts.

![A goal moves through the company](docs/images/demo.gif)

*Recorded in demo mode. The company, its customers and the answers are sample data.*

## The problem

An AI chat gives you one answer, and you have to find the mistakes yourself. Small businesses also need more than one kind of work: finding customers, writing to them, answering tickets, making invoices, checking CVs.

Kormi splits a goal into tasks for different agents and lets another agent review each result. Weak work goes back with feedback. Rules that code can check, such as totals in a table, are checked by code and not by a model. Emails, ticket replies and code changes wait for the owner's approval.

## Features

- **14 departments with 54 agents.** Each agent has one job, its own tools and a fixed reviewer.
- **Review loop.** A score below 7 out of 10 sends the work back, at most twice. Then the owner decides.
- **Checks in code.** Table totals, Python syntax, leaked keys, source marks and who may be contacted.
- **Memory.** Agents keep lessons from approved work, from reviewers and from the owner, and see the ones that fit the next task.
- **Lead search.** Finds businesses on OpenStreetMap that list no website, city by city, and shows them on a map.
- **Company documents.** Answers name the passage they come from. A source the agent has not seen is refused.
- **Hiring.** Compares CVs with the job and quotes the proof. Names, age, gender and religion are hidden from the agents as well as the app can find them.
- **Records and support.** Money, invoices, projects, stock and tickets.
- **Connections.** Telegram approvals, GitHub pull requests, email, and a call page in English and Bangla.
- **Any AI service.** Gemini, Groq, OpenAI, Claude, Ollama and others that copy the OpenAI format.

| Review with feedback | Leads on the map | CVs with proof |
|---|---|---|
| ![Review](docs/images/review.png) | ![Leads](docs/images/leads.png) | ![Hiring](docs/images/hiring.png) |

## Tech stack

- **Backend:** Python, FastAPI, SQLAlchemy, Pydantic
- **Database:** SQLite on your computer, or Postgres
- **Frontend:** plain JavaScript and CSS without a build step, Leaflet for the map
- **AI:** plain HTTP calls to the service you choose, no agent framework
- **Tests:** pytest and GitHub Actions

## How it works

```mermaid
flowchart LR
    Owner -->|goal| CEO[CEO agent plans]
    CEO --> Agent[Agent works with tools]
    Agent --> Code[Code checks hard rules]
    Code -->|broken rule| Agent
    Code --> Reviewer[Other agent reviews]
    Reviewer -->|below 7| Agent
    Reviewer -->|approved| Desk[Owner decides on emails, replies and code]
    Desk --> Report[CEO agent reports]
```

A worker thread takes one step at a time and saves every step in the database, so a goal can go on after a restart.

```
app/
  main.py      web server and most routes
  team/        agents, engine, tools, memory, routines
  ai/          AI services, encrypted keys, demo answers, usage
  leads/       map search and world data
  office/      books, documents, hiring, calls
  connect/     Telegram, GitHub, email
  api/         routes for records, files and settings
  static/      the pages
tests/         one file per part, and one per department
docs/guide.md  how every part works
```

## Setup

You need Python 3.12 or newer.

```
git clone https://github.com/Nazmussakib247/kormi.git
cd kormi
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
python run.py
```

Write a password after `OWNER_PASSWORD=` in `.env`, then open http://localhost:8000.

Without an AI service the app runs in demo mode with prepared answers. To get real work, open Company, then AI services, and add a key. Set `DEMO_FOR_VISITORS=true` to show a "Try the demo" button with sample data.

`render.yaml` can put the app on Render. The [guide](docs/guide.md) explains this and every setting.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest
```

The tests use prepared answers, so they check the app and not the quality of an AI model. For that, connect an AI service and run `python -m app.team.exam`. It gives each agent one real task and checks the result.

## Limits

- I have tested the app with prepared answers and local stand-ins for Telegram, GitHub and the map servers. Longer use with a real AI model is still to come, so I have no quality numbers yet.
- Agents make mistakes, and a second agent does not find all of them. Read the work before you use it.
- The model does not train itself. Memory means saved notes, and they are matched by words, not by meaning.
- The search knows only what is on OpenStreetMap. A business without a website there may still have one.
- One owner, one company, one running copy. There are no user roles.

## Future work

- Run the exam with several models and publish the scores
- Search memory and documents by meaning
- Accounts and roles for more than one person
- A public demo online

## License

[MIT](LICENSE). Libraries, fonts and map data have their own licenses, see [THIRD_PARTY.md](THIRD_PARTY.md).

Built by [Nazmus Sakib](https://nazmussakib.tech)
