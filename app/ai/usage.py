"""Writes down every question to an AI service, and stops at the limit for one day."""

from datetime import timedelta

from sqlalchemy import func, select

from app import config
from app.ai.llm import LLMError
from app.db import Usage, now


def check_limit(db):
    today = db.scalar(select(func.count()).select_from(Usage).where(Usage.created_at > now() - timedelta(days=1))) or 0
    if today >= config.MAX_CALLS_PER_DAY:
        raise LLMError(f"the limit of {config.MAX_CALLS_PER_DAY} AI calls for one day is reached")


def record(db, llm, agent, role, run_id=None, task_id=None):
    for call in getattr(llm, "calls", []):
        db.add(Usage(run_id=run_id, task_id=task_id, agent=agent, role=role, **call))
    db.commit()


def ask(db, llm, agent, system, prompt, shape, check=None):
    """One question outside of a goal."""
    if not llm.demo:
        check_limit(db)
    try:
        return llm.ask("worker", system, prompt, shape, check)
    finally:
        record(db, llm, agent, "worker")
