"""Gives every agent one real task and marks the answer.

    python -m app.team.exam                  test the agents that have no result yet
    python -m app.team.exam --agent cfo      test one agent again
    python -m app.team.exam --again          test everyone again
    python -m app.team.exam --show           print the results so far
"""

import argparse
import logging
import tempfile

from sqlalchemy import select

from app import config
from app.ai.llm import LLM, LLMError
from app.db import Company, ExamResult, Lead, Run, Task, make_session_factory, now
from app.team.agents import AGENTS, CEO, DEPARTMENTS
from app.team.engine import HOUSE_RULES, Engine, Review, Work
from app.team.exam_tasks import CEO_GOAL, COMPANY, LEADS, TASKS


def examine(llm, key):
    """Run the agent in its own small company, so exam work never mixes with real work."""
    with tempfile.TemporaryDirectory() as folder:
        sessions = make_session_factory(f"sqlite:///{folder}/exam.db")
        try:
            return run_exam(sessions, llm, key)
        finally:
            sessions.kw["bind"].dispose()


def run_exam(sessions, llm, key):
    agent = AGENTS[key]
    engine = Engine(sessions, llm)
    with sessions() as db:
        db.add(Company(id=1, **COMPANY))
        db.add_all([Lead(**lead) for lead in LEADS])
        run = Run(goal=CEO_GOAL if key == CEO else "Pass the exam", status="planning" if key == CEO else "running")
        db.add(run)
        db.commit()
        problems = []
        try:
            if key == CEO:
                brief = f"Split this goal into tasks for the right agents: {CEO_GOAL}"
                engine.plan(db, run)
                db.flush()
                tasks = db.scalars(select(Task).where(Task.run_id == run.id).order_by(Task.number)).all()
                document = run.plan + "\n\n" + "\n".join(
                    f"{t.number}. {t.title} ({AGENTS[t.agent].name}, after {t.depends_on or 'nothing'}): {t.brief}" for t in tasks
                )
                if len({AGENTS[t.agent].department for t in tasks}) < 2:
                    problems.append("used only one department for a goal that needs several")
                answer = document
            else:
                brief, *checks = TASKS[key]
                task = Task(run_id=run.id, number=1, title=brief[:100], brief=brief, agent=key, reviewer=agent.reviewer)
                db.add(task)
                db.commit()
                engine.work(db, run, task, [task])
                work = Work.model_validate(task.output)
                problems = [p for p in (check(work) for check in checks) if p]
                document = work.document
                answer = work.model_dump_json()
        except LLMError as e:
            if e.temporary:
                raise
            db.rollback()
            return ExamResult(agent=key, passed=False, score=None, problems=[f"gave no usable answer: {e}"[:600]],
                              feedback="", document="", calls=run.calls, created_at=now())

        points = "\n".join(f"- {c}" for c in agent.checks)
        review = llm.ask(
            "reviewer",
            f"You mark an exam for the job of {agent.name}. {agent.job}\n{HOUSE_RULES}\n\nCheck these points:\n{points}\n"
            f"- Does everything the task asks for\n\nBe strict. A score of {config.PASS_SCORE} means a customer could use it as it is.",
            f"{engine.background(db, run)}\n\nThe exam task: {brief}\n\nThe answer:\n{answer[:20000]}",
            Review,
        )
        passed = not problems and review.approved and review.score >= config.PASS_SCORE
        return ExamResult(agent=key, passed=passed, score=review.score, problems=problems, feedback=review.feedback,
                          document=document, calls=run.calls + 1, created_at=now())


def show(results):
    for d in DEPARTMENTS:
        print(f"\n{d.name}")
        for a in d.agents:
            r = results.get(a.key)
            if r is None:
                print(f"  {a.name:28} not tested yet")
                continue
            print(f"  {a.name:28} {'passed' if r.passed else 'FAILED'}  {f'{r.score}/10' if r.score else ''}")
            for problem in r.problems:
                print(f"      {problem}")
            if not r.passed and r.feedback:
                print(f"      {r.feedback}")
    passed = sum(r.passed for r in results.values())
    print(f"\n{passed} passed, {len(results) - passed} failed, {len(AGENTS) - len(results)} not tested yet.")


def main(arguments=None, llm=None, sessions=None):
    parser = argparse.ArgumentParser(prog="python -m app.team.exam")
    parser.add_argument("--agent", choices=sorted(AGENTS), metavar="NAME", help="test one agent, for example cfo")
    parser.add_argument("--again", action="store_true", help="test everyone again")
    parser.add_argument("--show", action="store_true", help="only print the results so far")
    options = parser.parse_args(arguments)
    sessions = sessions or make_session_factory()

    with sessions() as db:
        done = {r.agent for r in db.scalars(select(ExamResult))}
    if not options.show:
        llm = llm or LLM(sessions=sessions)
        if not llm.providers:
            print("Add an AI service on the Company page or a key in .env first. The exam needs a real model.")
            return 1
        waiting = [options.agent] if options.agent else [k for k in AGENTS if options.again or k not in done]
        for position, key in enumerate(waiting, 1):
            print(f"[{position}/{len(waiting)}] {AGENTS[key].name} ...", end=" ", flush=True)
            try:
                result = examine(llm, key)
            except LLMError as e:
                print(f"stopped.\n\n{e}. Finished results are saved.")
                print("If your free limit is used up, run the same command again later. It goes on from here.")
                break
            except KeyboardInterrupt:
                print("stopped. Finished results are saved.")
                break
            print("passed" if result.passed else "FAILED")
            with sessions() as db:
                db.merge(result)
                db.commit()

    with sessions() as db:
        show({r.agent: r for r in db.scalars(select(ExamResult)) if r.agent in AGENTS})
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    raise SystemExit(main())
