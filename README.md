# Kormi

An IT company run by AI agents that check each other's work.

You give the company a goal. The CEO agent splits it into tasks. Each task goes to one agent, and a different agent reviews the result. Work that is not good enough goes back with feedback until the reviewer approves it.

## How a task moves

1. An agent writes the work.
2. Code checks the hard rules, for example that an emailed lead exists and allows contact.
3. Another agent scores the work from 1 to 10. A score of 7 or more passes.
4. Below 7, the work goes back with feedback. This can happen twice.
5. If the reviewer is still not satisfied, the owner decides.

Emails wait for the owner by default. The Company page has a switch that lets the agents send without asking.

## The team

| Agent | Checked by |
|---|---|
| Marketing | Sales |
| Lead generation | Sales |
| Sales | Legal and compliance |
| Project manager | Developer |
| UI/UX designer | Developer |
| Developer | QA |
| QA | Project manager |
| DevOps | Developer |
| HR | Legal and compliance |
| Finance | Auditor |
| Auditor | Legal and compliance |
| Customer support | QA |
| Procurement | Finance |
| Legal and compliance | Project manager |

The CEO plans the work and writes the final report for the owner. To change the team, edit `app/agents.py`.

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
- It does not post to social media, make payments or deploy code. The agents write these things and a person uses them.
- Agents can be wrong. Two models reviewing each other catch many mistakes, but not all of them.

## Built with

Python, FastAPI, SQLAlchemy, Gemini, Groq, and plain JavaScript. Fonts: Anek by Ek Type (SIL Open Font License).
