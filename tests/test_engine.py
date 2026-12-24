from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import config
from app.agents import AGENTS, WORKERS
from app.db import Company, Email, Lead, Note, Run, Task, make_session_factory, now
from app.engine import (
    Action, Engine, Plan, PlannedTask, Report, Review, Work, owner_decision, send_queued_emails,
)
from app.llm import LLM, LLMError


class FakeLLM:
    """Gives back prepared answers and runs the same checks as the real client."""

    demo = False

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def ask(self, role, system, prompt, shape, check=None):
        self.asked.append((role, system, prompt))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        assert isinstance(answer, shape), f"expected {shape.__name__}, prepared {type(answer).__name__}"
        problem = check(answer) if check else None
        if problem:
            raise LLMError(problem)
        return answer


def plan(*tasks):
    return Plan(summary="A plan for the test", tasks=[
        PlannedTask(title=f"Task for {agent}", brief="Do the thing that is needed", agent=agent, depends_on=deps)
        for agent, deps in tasks
    ])


def work(text="A finished document for the test", actions=()):
    return Work(summary="Finished", document=text, actions=list(actions))


GOOD = Review(approved=True, score=9, feedback="Good work")
BAD = Review(approved=False, score=4, feedback="Add a clear next step")
REPORT = Report(report="Everything that was asked is done.")


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/test.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT"))
        db.add(Lead(id=1, company="Shop", person="Rina", email="rina@example.com", notes="Wants online orders"))
        db.commit()
    return factory


def start(sessions, *answers):
    llm = FakeLLM(*answers)
    engine = Engine(sessions, llm)
    with sessions() as db:
        run = Run(goal="Get more customers for the company")
        db.add(run)
        db.commit()
    while engine.step(run.id):
        pass
    return engine, llm, run.id


def load(sessions, run_id):
    db = sessions()
    return db, db.get(Run, run_id), db.scalars(select(Task).where(Task.run_id == run_id).order_by(Task.number)).all()


def email_action(**changes):
    values = dict(type="send_email", lead_id=1, subject="Online orders for Shop",
                  body="Hello Rina, would a short call about online orders help?")
    return Action(**{**values, **changes})


def test_nobody_reviews_their_own_work():
    for agent in WORKERS.values():
        assert agent.reviewer in AGENTS
        assert agent.reviewer != agent.key


def test_auditor_checks_the_finance_work(sessions):
    _, llm, _ = start(sessions, plan(("finance", [])), work("The total cost of the project is 1100"), GOOD, REPORT)
    role, system, prompt = llm.asked[2]
    assert role == "reviewer" and "You are the Auditor agent" in system and "The total cost of the project is 1100" in prompt


def test_readme_lists_the_real_team():
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    for agent in WORKERS.values():
        assert f"| {agent.name} | {AGENTS[agent.reviewer].name} |" in readme


def test_rejected_work_goes_back_with_feedback_and_is_then_approved(sessions):
    _, llm, run_id = start(sessions, plan(("marketing", [])), work("First version of the post"), BAD,
                           work("Second version of the post"), GOOD, REPORT)
    db, run, (task,) = load(sessions, run_id)
    assert run.status == "done"
    assert task.status == "approved" and task.version == 2
    assert task.output["document"] == "Second version of the post"
    second_try = llm.asked[3][2]
    assert "First version of the post" in second_try and "Add a clear next step" in second_try
    kinds = [n.kind for n in db.scalars(select(Note).order_by(Note.id))]
    assert kinds == ["submitted", "sent_back", "submitted", "approved"]


def test_low_score_is_not_approved_even_if_the_reviewer_says_so(sessions):
    kind = Review(approved=True, score=3, feedback="Fine I guess")
    _, _, run_id = start(sessions, plan(("qa", [])), work(), kind, work(), GOOD, REPORT)
    assert load(sessions, run_id)[2][0].version == 2


def test_owner_is_asked_when_reviewer_is_never_satisfied(sessions):
    engine, llm, run_id = start(sessions, plan(("marketing", [])), work(), BAD, work(), BAD, work(), BAD)
    db, run, (task,) = load(sessions, run_id)
    assert run.status == "waiting_owner" and task.status == "waiting_owner"

    owner_decision(db, engine, task, "revise", "Make it shorter")
    llm.answers = [work("Short version for the owner"), GOOD, REPORT]
    while engine.step(run_id):
        pass
    db, run, (task,) = load(sessions, run_id)
    assert run.status == "done" and task.output["document"] == "Short version for the owner"
    assert "Make it shorter" in llm.asked[-3][2]


def test_later_task_gets_the_earlier_result(sessions):
    _, llm, _ = start(sessions, plan(("pm", []), ("developer", [1])), work("The scope is five pages"), GOOD,
                      work("The code for the pages"), GOOD, REPORT)
    assert "The scope is five pages" in llm.asked[3][2]


def test_tasks_after_a_rejected_one_are_skipped(sessions):
    engine, llm, run_id = start(sessions, plan(("pm", []), ("developer", [1])), work(), BAD, work(), BAD, work(), BAD)
    db, _, (first, _) = load(sessions, run_id)
    owner_decision(db, engine, first, "reject")
    llm.answers = [REPORT]
    while engine.step(run_id):
        pass
    _, run, tasks = load(sessions, run_id)
    assert run.status == "done"
    assert [t.status for t in tasks] == ["rejected", "skipped"]


def test_approved_email_waits_for_the_owner_and_is_sent_once(sessions):
    engine, llm, run_id = start(sessions, plan(("sales", [])), work(actions=[email_action()]), GOOD)
    db, run, (task,) = load(sessions, run_id)
    assert run.status == "waiting_owner"
    assert db.scalars(select(Email)).all() == []

    owner_decision(db, engine, task, "approve")
    with pytest.raises(ValueError):
        owner_decision(db, engine, task, "approve")
    sent = []
    for _ in range(2):
        send_queued_emails(sessions, lambda *a: sent.append(a))
    assert [s[0] for s in sent] == ["rina@example.com"]
    with sessions() as db:
        assert db.get(Lead, 1).status == "contacted"


def test_auto_send_skips_the_owner(sessions):
    with sessions() as db:
        db.get(Company, 1).auto_send = True
        db.commit()
    _, _, run_id = start(sessions, plan(("sales", [])), work(actions=[email_action()]), GOOD, REPORT)
    db, run, _ = load(sessions, run_id)
    assert run.status == "done"
    assert db.scalar(select(Email)).status == "queued"


@pytest.mark.parametrize("agent, action, change", [
    ("marketing", email_action(), {}),
    ("sales", email_action(lead_id=99), {}),
    ("sales", email_action(body="Hello [Your Name], do you have time for a call?"), {}),
    ("sales", email_action(subject="Hi\nBcc: everyone@example.com"), {}),
    ("sales", email_action(), {"do_not_contact": True}),
    ("sales", email_action(), {"email": ""}),
    ("sales", email_action(), {"emailed_at": now() - timedelta(days=1)}),
    ("leadgen", Action(type="score_lead", lead_id=1), {}),
])
def test_actions_that_break_the_rules_never_reach_a_reviewer(sessions, agent, action, change):
    with sessions() as db:
        for key, value in change.items():
            setattr(db.get(Lead, 1), key, value)
        db.commit()
    _, llm, run_id = start(sessions, plan((agent, [])), work(actions=[action]))
    _, run, (task,) = load(sessions, run_id)
    assert run.status == "paused" and task.status == "queued"
    assert all(role == "worker" for role, _, _ in llm.asked)


def test_lead_marked_do_not_contact_after_approval_is_not_emailed(sessions):
    engine, _, run_id = start(sessions, plan(("sales", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "approve")
    db.get(Lead, 1).do_not_contact = True
    db.commit()
    sent = []
    send_queued_emails(sessions, lambda *a: sent.append(a))
    assert sent == []


def test_email_interrupted_by_a_restart_is_not_sent_again(sessions):
    engine, _, run_id = start(sessions, plan(("sales", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "approve")
    db.scalar(select(Email)).status = "sending"
    db.commit()
    sent = []
    send_queued_emails(sessions, lambda *a: sent.append(a))
    assert sent == []


def test_lead_scores_are_saved_after_approval(sessions):
    action = Action(type="score_lead", lead_id=1, score=80, reason="Asked for online orders")
    start(sessions, plan(("leadgen", [])), work(actions=[action]), GOOD, REPORT)
    with sessions() as db:
        lead = db.get(Lead, 1)
        assert (lead.score, lead.status) == (80, "good")


def test_plan_with_unknown_agent_or_wrong_order_is_refused(sessions):
    for bad in (plan(("astronaut", [])), plan(("pm", [2]), ("qa", []))):
        _, _, run_id = start(sessions, bad)
        assert load(sessions, run_id)[1].status == "paused"


def test_run_carries_on_after_an_ai_failure(sessions):
    engine, llm, run_id = start(sessions, plan(("qa", [])), work("Kept from before the failure"), LLMError("down"))
    db, run, (task,) = load(sessions, run_id)
    assert run.status == "paused" and task.status == "in_review"
    run.status = "running"
    db.commit()
    llm.answers = [GOOD, REPORT]
    while engine.step(run_id):
        pass
    db, run, (task,) = load(sessions, run_id)
    assert run.status == "done" and task.output["document"] == "Kept from before the failure"


def test_stop_while_the_model_is_thinking(sessions):
    class StopsMidway(FakeLLM):
        def ask(self, *args, **kwargs):
            answer = super().ask(*args, **kwargs)
            if isinstance(answer, Work):
                with sessions() as db:
                    db.scalar(select(Run)).status = "stopped"
                    db.commit()
            return answer

    engine = Engine(sessions, StopsMidway(plan(("qa", [])), work()))
    with sessions() as db:
        run = Run(goal="Stop this one halfway")
        db.add(run)
        db.commit()
    while engine.step(run.id):
        pass
    _, run, (task,) = load(sessions, run.id)
    assert run.status == "stopped" and task.output is None


def test_call_limit_pauses_the_run(sessions, monkeypatch):
    monkeypatch.setattr(config, "MAX_CALLS_PER_RUN", 2)
    _, _, run_id = start(sessions, plan(("qa", [])), work(), GOOD)
    run = load(sessions, run_id)[1]
    assert run.status == "paused" and "limit" in run.error


class Provider:
    def __init__(self, name, *answers):
        self.name, self.answers, self.prompts = name, list(answers), []

    def complete(self, system, prompt):
        self.prompts.append(prompt)
        return self.answers.pop(0)


GOOD_JSON = '```json\n{"approved": true, "score": 8, "feedback": "Good work"}\n```'


def test_reviewer_uses_the_other_model():
    first, second = Provider("first", GOOD_JSON), Provider("second", GOOD_JSON)
    LLM([first, second], pause=0).ask("reviewer", "s", "p", Review)
    assert (len(first.prompts), len(second.prompts)) == (0, 1)


def test_unusable_answer_is_asked_again_with_the_reason():
    provider = Provider("one", "not json", '{"approved": true, "score": 50, "feedback": "x"}', GOOD_JSON)
    assert LLM([provider], pause=0).ask("worker", "s", "p", Review).score == 8
    assert "rejected" in provider.prompts[1]


def test_without_a_provider_there_is_an_error():
    with pytest.raises(LLMError):
        LLM([], pause=0).ask("worker", "s", "p", Review)
