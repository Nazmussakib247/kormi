from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import config
from app.db import Company, Email, Lead, Memory, Note, Run, Task, ToolUse, make_session_factory, now
from app.team.agents import AGENTS, DEPARTMENTS, WORKERS
from app.team.engine import (
    Action, Engine, Plan, PlannedTask, Report, Review, ReviewStep, Work, WorkStep, owner_decision, send_queued_emails,
)
from app.ai.llm import LLM, LLMError
from app.team.tools import ToolError, calculate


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
        if isinstance(answer, (Work, Review)) and shape is not Review:
            answer = shape(final=answer)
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


def test_guide_lists_the_real_team():
    guide = (Path(__file__).parent.parent / "docs" / "guide.md").read_text(encoding="utf-8")
    for d in DEPARTMENTS:
        assert f"| {d.name} | {', '.join(a.name for a in d.agents)} | {', '.join(d.people)} |".replace("|  |", "| |") in guide


def use(tool, **arguments):
    return WorkStep(tool=tool, arguments=arguments)


def test_agent_sees_a_tool_result_before_its_next_step(sessions):
    _, llm, run_id = start(sessions, plan(("content_writer", [])), use("calculator", expression="0.1 + 0.2"),
                           use("list_leads", query="shop"), work(), GOOD, REPORT)
    assert "0.1 + 0.2 = 0.3" in llm.asked[2][2]
    assert "Wants online orders" in llm.asked[3][2]
    db = sessions()
    assert [u.tool for u in db.scalars(select(ToolUse).order_by(ToolUse.id))] == ["calculator", "list_leads"]


def test_tool_mistakes_go_back_to_the_agent(sessions):
    _, llm, run_id = start(sessions, plan(("content_writer", [])), use("calculator", expression="ten plus two"),
                           use("calculator"), use("read_task", number=1), work(), GOOD, REPORT)
    assert load(sessions, run_id)[1].status == "done"
    assert llm.asked[4][2].count("Result: Error") == 3


def test_agent_cannot_use_a_tool_it_does_not_have(sessions):
    _, _, run_id = start(sessions, plan(("software_engineer", [])), use("list_leads"))
    assert "there is no tool" in load(sessions, run_id)[1].error


def test_tools_run_out(sessions, monkeypatch):
    monkeypatch.setattr(config, "MAX_STEPS", 2)
    steps = [use("calculator", expression=f"{n} + 1") for n in range(3)]
    _, llm, run_id = start(sessions, plan(("content_writer", [])), *steps)
    assert "no tool uses are left" in load(sessions, run_id)[1].error
    assert "Finish now." in llm.asked[-1][2]


def test_steps_are_kept_when_the_ai_fails_halfway(sessions):
    engine, llm, run_id = start(sessions, plan(("content_writer", [])), use("calculator", expression="2 * 21"), LLMError("down"))
    db, run, _ = load(sessions, run_id)
    run.status = "running"
    db.commit()
    llm.answers = [work(), GOOD, REPORT]
    while engine.step(run_id):
        pass
    assert "2 * 21 = 42" in llm.asked[3][2]


def test_money_work_must_use_the_calculator(sessions):
    _, _, run_id = start(sessions, plan(("accountant", [])), work("The total cost of the project is 1100"))
    assert "use the calculator" in load(sessions, run_id)[1].error


def test_auditor_recalculates_the_accountants_figures(sessions):
    add = {"tool": "calculator", "arguments": {"expression": "500 + 600"}}
    _, llm, run_id = start(sessions, plan(("accountant", [])), WorkStep(**add), work("The total cost of the project is 1100"),
                           ReviewStep(**add), GOOD, REPORT)
    assert load(sessions, run_id)[1].status == "done"
    role, system, prompt = llm.asked[4]
    assert role == "reviewer" and "You are the Internal auditor agent" in system and "500 + 600 = 1100" in prompt


def test_memory_counts_only_after_approval_and_helps_later(sessions):
    lesson = "Shop owners answer faster when the message is short."
    engine, llm, first = start(sessions, plan(("content_writer", [])), use("remember", text=lesson), work(), BAD, LLMError("down"))
    db = sessions()
    assert db.scalar(select(Memory)).active is False
    db.get(Run, first).status = "running"
    db.commit()
    llm.answers = [work("A short message for shop owners"), GOOD, REPORT]
    while engine.step(first):
        pass
    assert lesson in llm.asked[-2][2]

    _, llm, _ = start(sessions, plan(("content_writer", [])), use("search_memory", query="message for owners"), work(), GOOD, REPORT)
    assert lesson in llm.asked[1][2]
    assert "A short message for shop owners" in llm.asked[2][2]


def test_owner_feedback_is_remembered_by_that_agent_only(sessions):
    engine, llm, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "revise", "Never write to people on Fridays")
    saved = db.scalars(select(Memory)).all()
    assert [(m.agent, m.from_owner, m.active) for m in saved] == [("sales_executive", True, True)]
    db.get(Run, run_id).status = "stopped"
    db.commit()
    _, llm, _ = start(sessions, plan(("sales_executive", []), ("content_writer", [])), work(), GOOD, work(), GOOD, REPORT)
    assert "Fridays" in llm.asked[1][2] and "Fridays" not in llm.asked[3][2]


def test_agent_that_left_the_team_does_not_block_a_run(sessions):
    engine, llm, run_id = start(sessions, plan(("content_writer", [])), LLMError("down"))
    db, run, (task,) = load(sessions, run_id)
    task.agent, run.status = "astronaut", "running"
    db.commit()
    llm.answers = [REPORT]
    while engine.step(run_id):
        pass
    assert load(sessions, run_id)[1].status == "done"


@pytest.mark.parametrize("sum_, answer", [
    ("0.1 + 0.2", "0.3"), ("(300 + 600 + 200) * 1.15", "1265"), ("sum([10, 20, 30.5])", "60.5"), ("round(10 / 3, 2)", "3.33"),
    ("round(2.5)", "3"), ("-4 + 10 % 3", "-3"), ("১০০ * ১২", "1200"), ("1000 * 1.1 ** 2", "1210"),
])
def test_calculator(sum_, answer):
    assert calculate(sum_) == answer


@pytest.mark.parametrize("sum_", [
    "__import__('os').system('ls')", "open('.env').read()", "(1).__class__", "9**9**9", "((9**99)**99)**99", "1 / 0", "'a' * 9",
    "[1 for x in [1]]", "round(1, 99999)", "min()", "1,000 + 1", "(" * 300, "1e400", "True + 1",
])
def test_calculator_refuses_everything_else(sum_):
    with pytest.raises(ToolError):
        calculate(sum_)


def test_rejected_work_goes_back_with_feedback_and_is_then_approved(sessions):
    _, llm, run_id = start(sessions, plan(("content_writer", [])), work("First version of the post"), BAD,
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
    _, _, run_id = start(sessions, plan(("qc_inspector", [])), work(), kind, work(), GOOD, REPORT)
    assert load(sessions, run_id)[2][0].version == 2


def test_owner_is_asked_when_reviewer_is_never_satisfied(sessions):
    engine, llm, run_id = start(sessions, plan(("content_writer", [])), work(), BAD, work(), BAD, work(), BAD)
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
    _, llm, _ = start(sessions, plan(("project_manager", []), ("software_engineer", [1])), work("The scope is five pages"), GOOD,
                      work("The code for the pages"), GOOD, REPORT)
    assert "The scope is five pages" in llm.asked[3][2]


def test_tasks_after_a_rejected_one_are_skipped(sessions):
    engine, llm, run_id = start(sessions, plan(("project_manager", []), ("software_engineer", [1])), work(), BAD, work(), BAD, work(), BAD)
    db, _, (first, _) = load(sessions, run_id)
    owner_decision(db, engine, first, "reject")
    llm.answers = [REPORT]
    while engine.step(run_id):
        pass
    _, run, tasks = load(sessions, run_id)
    assert run.status == "done"
    assert [t.status for t in tasks] == ["rejected", "skipped"]


def test_approved_email_waits_for_the_owner_and_is_sent_once(sessions):
    engine, llm, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD)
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
    _, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD, REPORT)
    db, run, _ = load(sessions, run_id)
    assert run.status == "done"
    assert db.scalar(select(Email)).status == "queued"


@pytest.mark.parametrize("agent, action, change", [
    ("content_writer", email_action(), {}),
    ("sales_executive", email_action(lead_id=99), {}),
    ("sales_executive", email_action(body="Hello [Your Name], do you have time for a call?"), {}),
    ("sales_executive", email_action(subject="Hi\nBcc: everyone@example.com"), {}),
    ("sales_executive", email_action(), {"do_not_contact": True}),
    ("sales_executive", email_action(), {"email": ""}),
    ("sales_executive", email_action(), {"emailed_at": now() - timedelta(days=1)}),
    ("lead_generator", Action(type="score_lead", lead_id=1), {}),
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
    engine, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "approve")
    db.get(Lead, 1).do_not_contact = True
    db.commit()
    sent = []
    send_queued_emails(sessions, lambda *a: sent.append(a))
    assert sent == []


def test_email_interrupted_by_a_restart_is_not_sent_again(sessions):
    engine, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "approve")
    db.scalar(select(Email)).status = "sending"
    db.commit()
    sent = []
    send_queued_emails(sessions, lambda *a: sent.append(a))
    assert sent == []


def test_lead_scores_are_saved_after_approval(sessions):
    action = Action(type="score_lead", lead_id=1, score=80, reason="Asked for online orders")
    start(sessions, plan(("lead_generator", [])), work(actions=[action]), GOOD, REPORT)
    with sessions() as db:
        lead = db.get(Lead, 1)
        assert (lead.score, lead.status) == (80, "good")


def test_plan_with_unknown_agent_or_wrong_order_is_refused(sessions):
    for bad in (plan(("astronaut", [])), plan(("project_manager", [2]), ("qc_inspector", []))):
        _, _, run_id = start(sessions, bad)
        assert load(sessions, run_id)[1].status == "paused"


def test_run_carries_on_after_an_ai_failure(sessions):
    engine, llm, run_id = start(sessions, plan(("qc_inspector", [])), work("Kept from before the failure"), LLMError("down"))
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
            if isinstance(answer, WorkStep):
                with sessions() as db:
                    db.scalar(select(Run)).status = "stopped"
                    db.commit()
            return answer

    engine = Engine(sessions, StopsMidway(plan(("qc_inspector", [])), work()))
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
    _, _, run_id = start(sessions, plan(("qc_inspector", [])), work(), GOOD)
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
