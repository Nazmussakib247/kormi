"""Tells the owner on Telegram when something waits, and takes the answer there."""

import hmac
import logging
import secrets
import threading
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select

from app import config, settings
from app.db import Notice, Run, Task, get_company, now
from app.team.agents import AGENTS
from app.team.engine import owner_decision
from app.team.routines import BUSY

log = logging.getLogger("kormi.telegram")
KEYS = ("telegram_token", "telegram_chat", "telegram_code", "telegram_until", "telegram_offset", "telegram_note", "telegram_name")
HELP = "Send /goal and what the company should do, or /status to see how things are. When something needs you, I send it here with buttons."


class TelegramError(Exception):
    pass


def call(token, method, wait=15, **data):
    """Ask Telegram. The token is part of the address, so an address never goes into an error message."""
    try:
        response = httpx.post(f"{config.TELEGRAM_URL}/bot{token}/{method}", json=data, timeout=wait)
        answer = response.json()
    except (httpx.HTTPError, ValueError) as e:
        raise TelegramError(f"Telegram could not be reached ({type(e).__name__}).") from None
    if not answer.get("ok"):
        raise TelegramError("The bot token is not right." if response.status_code in (401, 404) else f"Telegram said: {answer.get('description', 'no')}")
    return answer["result"]


def connect(db, token):
    """Check a token and make a code. Whoever sends that code to the bot first is the owner."""
    name = call(token, "getMe")["username"]
    settings.drop(db, *KEYS)
    code = secrets.token_hex(4)
    settings.put(db, "telegram_token", token)
    settings.put(db, "telegram_name", name)
    settings.put(db, "telegram_code", code)
    settings.put(db, "telegram_until", (now() + timedelta(minutes=20)).isoformat())
    db.commit()


def state(db):
    linked = bool(settings.get(db, "telegram_chat"))
    return {"bot": settings.get(db, "telegram_name"), "linked": linked, "code": "" if linked else settings.get(db, "telegram_code")}


def going_out(task):
    """The exact words that leave the company, so the owner does not approve them unseen."""
    parts = []
    for a in (task.output or {}).get("actions", []):
        if a["type"] == "send_email":
            parts.append(f"Email: {a['subject']}\n{a['body']}")
        elif a["type"] == "reply_ticket":
            parts.append(f"Reply:\n{a['body']}")
        elif a["type"] == "open_pull_request":
            parts.append(f"Pull request: {a['pull']['title']}\nFiles: {', '.join(f['path'] for f in a['pull']['files'])}")
    return "\n\n".join(parts) or (task.output or {}).get("document", "")


class Bot(threading.Thread):
    def __init__(self, sessions, engine, wake):
        super().__init__(daemon=True, name="kormi-telegram")
        self.sessions, self.engine, self.wake = sessions, engine, wake
        self.quit = threading.Event()

    def stop(self):
        self.quit.set()

    def run(self):
        while not self.quit.is_set():
            try:
                pause = 0 if self.step() else 5
            except TelegramError as e:
                log.warning("%s", e)
                pause = 30
            except Exception as e:
                log.error("Telegram step failed: %s", type(e).__name__)
                pause = 30
            self.quit.wait(pause)

    def step(self, wait=5):
        """Send what is new, then read what the owner wrote. Returns False when no bot is set up."""
        with self.sessions() as db:
            token, chat = settings.get(db, "telegram_token"), settings.get(db, "telegram_chat")
            if not token:
                return False
            if chat:
                self.tell(db, token, chat)
            offset = int(settings.get(db, "telegram_offset") or 0)
        for update in call(token, "getUpdates", wait=wait + 15, offset=offset, timeout=wait, allowed_updates=["message", "callback_query"]):
            with self.sessions() as db:
                # Marked as read first, so a message that causes an error is not read forever.
                settings.put(db, "telegram_offset", update["update_id"] + 1)
                db.commit()
                self.read(db, token, update)
        return True

    def tell(self, db, token, chat):
        news = []
        for task in db.scalars(select(Task).join(Run, Run.id == Task.run_id).where(Task.status == "waiting_owner", Run.status != "stopped", Run.demo.is_(False))):
            text = f"{task.title}\n{AGENTS[task.agent].name if task.agent in AGENTS else task.agent}\n\n{task.owner_reason}\n\n{going_out(task)}"
            # The version is part of the button, so an old message cannot approve a newer text.
            tail = f"{task.id}:{task.version}"
            news.append((f"task:{tail}:{task.tries}", text, [[{"text": "Approve", "callback_data": f"approve:{tail}"}, {"text": "Reject", "callback_data": f"reject:{tail}"}],
                                                             [{"text": "Send back with a note", "callback_data": f"revise:{tail}"}]]))
        for run in db.scalars(select(Run).where(Run.demo.is_(False), Run.status.in_(("done", "paused"))).order_by(Run.id.desc()).limit(20)):
            if run.status == "done":
                news.append((f"done:{run.id}", f"Finished: {run.goal}\n\n{run.report}", None))
            else:
                news.append((f"paused:{run.id}:{run.calls}", f"Paused: {run.goal}\n\n{run.error}\n\nOpen the app to continue.", None))
        for key, text, buttons in news:
            if db.get(Notice, key):
                continue
            db.add(Notice(key=key))
            db.commit()
            self.say(token, chat, text, buttons)

    def say(self, token, chat, text, buttons=None):
        if len(text) > 3900:
            text = text[:3900] + "\n\n(Cut here. Read the rest in the app before you decide.)"
        call(token, "sendMessage", chat_id=chat, text=text, **({"reply_markup": {"inline_keyboard": buttons}} if buttons else {}))

    def read(self, db, token, update):
        press = update.get("callback_query")
        message = press.get("message") if press else update.get("message")
        if not message:
            return
        chat = str(message["chat"]["id"])
        owner = settings.get(db, "telegram_chat")
        if not owner:
            self.link(db, token, chat, message)
        elif chat != owner:
            return
        elif press:
            call(token, "answerCallbackQuery", callback_query_id=press["id"])
            self.say(token, chat, self.pressed(db, press.get("data", "")))
        elif message.get("text"):
            self.say(token, chat, self.written(db, message["text"].strip()))

    def link(self, db, token, chat, message):
        code, until = settings.get(db, "telegram_code"), settings.get(db, "telegram_until")
        said = (message.get("text") or "").removeprefix("/start").strip()
        if message["chat"].get("type") != "private" or not code or now() > datetime.fromisoformat(until):
            return
        if not hmac.compare_digest(said.encode(), code.encode()):
            tries = int(settings.get(db, "telegram_note") or 0) + 1
            settings.put(db, "telegram_note", tries)
            if tries >= 10:
                settings.drop(db, "telegram_code")
            db.commit()
            return
        settings.put(db, "telegram_chat", chat)
        settings.drop(db, "telegram_code", "telegram_until", "telegram_note")
        for task in db.scalars(select(Run).where(Run.status == "done")):
            db.merge(Notice(key=f"done:{task.id}"))
        db.commit()
        self.say(token, chat, f"Connected to {get_company(db).name}. {HELP}")

    def pressed(self, db, data):
        try:
            decision, number, version = data.split(":")
            task = db.get(Task, int(number))
        except ValueError:
            return "I do not know this button."
        if task is None or task.status != "waiting_owner" or task.version != int(version):
            return "This one is already decided."
        if decision == "revise":
            settings.put(db, "telegram_note", f"{number}:{version}")
            db.commit()
            return f"What should change in \"{task.title}\"? Write it in your next message."
        return self.decide(db, task, decision, "")

    def decide(self, db, task, decision, note):
        try:
            owner_decision(db, self.engine, task, decision, note)
        except ValueError as e:
            return str(e)
        self.wake()
        return {"approve": "Approved", "reject": "Rejected", "revise": "Sent back"}[decision] + f": {task.title}"

    def written(self, db, text):
        waiting = settings.get(db, "telegram_note")
        if text.startswith("/"):
            settings.drop(db, "telegram_note")
            db.commit()
            command, _, rest = text.partition(" ")
            command = command.split("@")[0]
            if command == "/status":
                return self.status(db)
            if command == "/goal":
                return self.goal(db, rest.strip())
            return HELP
        if waiting:
            settings.drop(db, "telegram_note")
            db.commit()
            number, version = waiting.split(":")
            task = db.get(Task, int(number))
            if task and task.status == "waiting_owner" and task.version == int(version):
                return self.decide(db, task, "revise", text[:2000])
            return "This one is already decided."
        return HELP

    def goal(self, db, text):
        if not 10 <= len(text) <= 2000:
            return "Write the goal after /goal, for example: /goal Prepare an offer for a dental clinic"
        if db.scalar(select(Run.id).where(Run.status.in_(BUSY)).limit(1)):
            return "The team is still on another goal. Try again when it is finished."
        if getattr(self.engine.llm, "demo", False):
            return "Add an AI service in the app first."
        db.add(Run(goal=text))
        db.commit()
        self.wake()
        return "The team has started."

    def status(self, db):
        runs = db.scalars(select(Run).where(Run.status.in_((*BUSY, "waiting_owner"))).order_by(Run.id)).all()
        if not runs:
            return "Nobody is working right now."
        return "\n\n".join(f"{r.goal}\n{r.activity or {'waiting_owner': 'Waiting for you', 'paused': f'Paused. {r.error}'}.get(r.status, 'Working')}" for r in runs)
