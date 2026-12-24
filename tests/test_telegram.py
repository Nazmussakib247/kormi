import logging
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import config, settings
from app.connect import telegram
from app.db import Company, Email, Lead, Run, Setting, Task, make_session_factory, now
from app.team.engine import Engine
from tests.test_engine import GOOD, REPORT, FakeLLM, email_action, plan, work

TOKEN = "123456:secret-bot-token"


class Phone:
    """Pretends to be Telegram."""

    def __init__(self):
        self.sent, self.updates, self.number = [], [], 0

    def __call__(self, token, method, wait=15, **data):
        assert token == TOKEN
        if method == "getMe":
            return {"username": "nexora_bot"}
        if method == "getUpdates":
            return [u for u in self.updates if u["update_id"] >= data["offset"]]
        self.sent.append((method, data))
        return {}

    def says(self, text, chat=7, kind="private"):
        self.number += 1
        self.updates.append({"update_id": self.number, "message": {"text": text, "chat": {"id": chat, "type": kind}}})

    def presses(self, data, chat=7):
        self.number += 1
        self.updates.append({"update_id": self.number, "callback_query": {"id": "1", "data": data, "message": {"chat": {"id": chat, "type": "private"}}}})

    @property
    def texts(self):
        return [d["text"] for m, d in self.sent if m == "sendMessage"]


@pytest.fixture
def phone(monkeypatch):
    p = Phone()
    monkeypatch.setattr(telegram, "call", p)
    return p


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/t.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT", services="Websites"))
        db.add(Lead(id=1, company="Shop", person="Rina", email="rina@example.com"))
        db.commit()
    return factory


@pytest.fixture
def bot(sessions, phone):
    engine = Engine(sessions, FakeLLM())
    b = telegram.Bot(sessions, engine, lambda: None)
    with sessions() as db:
        telegram.connect(db, TOKEN)
        phone.says(f"/start {telegram.state(db)['code']}")
    b.step()
    return b


def waiting_email(bot):
    bot.engine.llm.answers = [plan(("sales_executive", [])), work("One email to Rina.", [email_action()]), GOOD]
    with bot.sessions() as db:
        run = Run(goal="Write to the shop")
        db.add(run)
        db.commit()
    while bot.engine.step(run.id):
        pass
    bot.step()
    with bot.sessions() as db:
        return db.scalar(select(Task).where(Task.run_id == run.id))


def test_only_the_code_links_a_chat(sessions, phone):
    b = telegram.Bot(sessions, Engine(sessions, FakeLLM()), lambda: None)
    assert b.step() is False
    with sessions() as db:
        telegram.connect(db, TOKEN)
        code = telegram.state(db)["code"]
    phone.says("/start wrong")
    phone.says(f"/start {code}", chat=8, kind="group")
    b.step()
    assert phone.sent == []
    phone.says(f"/start {code}")
    phone.says("/status", chat=99)
    b.step()
    assert len(phone.texts) == 1 and "Connected to Test IT" in phone.texts[0]
    with sessions() as db:
        assert telegram.state(db) == {"bot": "nexora_bot", "linked": True, "code": ""}


def test_code_runs_out_and_guessing_ends_it(sessions, phone):
    b = telegram.Bot(sessions, Engine(sessions, FakeLLM()), lambda: None)
    with sessions() as db:
        telegram.connect(db, TOKEN)
        code = telegram.state(db)["code"]
        settings.put(db, "telegram_until", (now() - timedelta(minutes=1)).isoformat())
        db.commit()
    phone.says(code)
    b.step()
    with sessions() as db:
        assert not telegram.state(db)["linked"]
        telegram.connect(db, TOKEN)
        code = telegram.state(db)["code"]
    for _ in range(10):
        phone.says("guess")
    phone.says(code)
    b.step()
    with sessions() as db:
        assert not telegram.state(db)["linked"]


def test_owner_sees_the_exact_email_once_and_approves_it(bot, phone):
    task = waiting_email(bot)
    bot.step()
    news = [d for m, d in phone.sent if "reply_markup" in d]
    assert len(news) == 1 and "would a short call about online orders help?" in news[0]["text"]
    phone.presses(f"approve:{task.id}:{task.version}", chat=99)
    bot.step()
    with bot.sessions() as db:
        assert db.get(Task, task.id).status == "waiting_owner"
    phone.presses(news[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"])
    phone.presses(f"approve:{task.id}:{task.version}")
    bot.step()
    assert phone.texts[-2].startswith("Approved") and "already decided" in phone.texts[-1]
    with bot.sessions() as db:
        assert db.get(Task, task.id).status == "approved" and len(db.scalars(select(Email)).all()) == 1


def test_an_old_button_cannot_approve_a_newer_text(bot, phone):
    task = waiting_email(bot)
    phone.presses(f"revise:{task.id}:1")
    phone.says("Mention that we are from Khulna")
    bot.step()
    bot.engine.llm.answers = [work("A new email to Rina.", [email_action(body="Hello Rina, we are from Khulna. Shall we talk about orders?")]), GOOD]
    while bot.engine.step(task.run_id):
        pass
    assert "Mention that we are from Khulna" in bot.engine.llm.asked[-2][2]
    phone.presses(f"approve:{task.id}:1")
    bot.step()
    assert "already decided" in phone.texts[-1]
    with bot.sessions() as db:
        assert db.get(Task, task.id).status == "waiting_owner"
    assert any("we are from Khulna" in d["text"] for m, d in phone.sent if "reply_markup" in d)


def test_goal_status_and_report(bot, phone):
    phone.says("/goal short")
    phone.says("/goal Prepare an offer for a dental clinic")
    phone.says("/goal Prepare an offer for another clinic")
    phone.says("/status")
    bot.step()
    assert "Write the goal after" in phone.texts[-4] and phone.texts[-3] == "The team has started." and "still on another goal" in phone.texts[-2]
    assert "dental clinic" in phone.texts[-1]
    with bot.sessions() as db:
        run = db.scalar(select(Run))
        run.status, run.report = "done", "The offer is ready."
        db.commit()
    bot.step()
    bot.step()
    assert sum("The offer is ready." in t for t in phone.texts) == 1


def test_token_is_encrypted_and_never_in_an_error_or_log(sessions, phone, monkeypatch, caplog):
    with sessions() as db:
        telegram.connect(db, TOKEN)
        assert all(TOKEN not in s.value for s in db.scalars(select(Setting)))
    monkeypatch.undo()
    monkeypatch.setattr(config, "TELEGRAM_URL", "http://127.0.0.1:9")
    import app.main  # sets the log levels
    with caplog.at_level(logging.INFO, logger="kormi"), pytest.raises(telegram.TelegramError) as error:
        telegram.call(TOKEN, "getMe")
    assert TOKEN not in str(error.value) and error.value.__cause__ is None and TOKEN not in caplog.text
    assert logging.getLogger("httpx").level == logging.WARNING and app.main
