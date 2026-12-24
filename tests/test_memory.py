from sqlalchemy import create_engine, inspect, select, text

from app.db import Memory, Note, Run, make_session_factory
from app.team import memory
from app.team.engine import owner_decision
from tests.test_engine import BAD, GOOD, REPORT, email_action, load, plan, sessions, start, work


def remember(db, agent="content_writer", **fields):
    db.add(Memory(**{"agent": agent, "active": True, **fields}))
    db.commit()


def test_reviewer_feedback_is_learned_once_the_better_version_is_approved(sessions):
    start(sessions, plan(("content_writer", [])), work(), BAD, work("A better version of the document"), GOOD, REPORT)
    db = sessions()
    (saved,) = db.scalars(select(Memory)).all()
    assert saved.active and saved.from_reviewer and not saved.from_owner and "Add a clear next step" in saved.text
    _, llm, run_id = start(sessions, plan(("content_writer", [])), work(), GOOD, REPORT)
    assert "From your reviewer: " in llm.asked[1][2] and "Add a clear next step" in llm.asked[1][2]
    note = db.scalar(select(Note).where(Note.run_id == run_id, Note.kind == "recalled"))
    assert note.author == "content_writer" and "Add a clear next step" in note.text


def test_feedback_that_was_never_followed_is_not_learned(sessions):
    engine, _, run_id = start(sessions, plan(("content_writer", [])), work(), BAD, work(), BAD, work(), BAD)
    db, _, (task,) = load(sessions, run_id)
    assert task.status == "waiting_owner"
    before = len(db.scalars(select(Memory)).all())
    assert before == task.version - 1 and not db.scalars(select(Memory).where(Memory.active)).all()
    owner_decision(db, engine, task, "reject")
    assert db.scalars(select(Memory)).all() == []


def test_reason_for_a_rejection_is_kept_and_the_reviewer_sees_it_too(sessions):
    engine, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "reject", "We never offer a discount")
    (saved,) = db.scalars(select(Memory)).all()
    assert saved.active and saved.from_owner and "rejected the work: We never offer a discount" in saved.text
    db.get(Run, run_id).status = "stopped"
    db.commit()
    _, llm, _ = start(sessions, plan(("sales_executive", []), ("content_writer", [])), work(), GOOD, work(), GOOD, REPORT)
    assert ["discount" in asked[2] for asked in llm.asked[:5]] == [False, True, True, False, False]


def test_the_notes_that_fit_the_task_come_first(sessions):
    db = sessions()
    remember(db, text="Dental clinics want patients to book online.")
    for i in range(30):
        remember(db, text=f"Something small about picture number {i}")
    remember(db, text="দাঁতের ক্লিনিকের রোগীরা অনলাইনে সময় নিতে চায়।", agent="market_researcher")
    found = [m.text for m in memory.pick(db, "content_writer", False, "Write an offer for a dental clinic")]
    assert len(found) == memory.SHOWN and "Dental clinics want patients to book online." in found
    assert "Something small about picture number 29" in found and not any("দাঁতের" in t for t in found)


def test_fitting_works_for_bangla_word_endings(sessions):
    db = sessions()
    remember(db, text="ক্লিনিকের রোগীরা অনলাইনে সময় নিতে চায়।")
    for i in range(20):
        remember(db, text=f"ছবি নিয়ে ছোট কথা {i}")
    assert any("রোগীরা" in m.text for m in memory.pick(db, "content_writer", False, "একটা ক্লিনিক এর জন্য প্রস্তাব"))


def test_newest_words_of_the_owner_are_always_there(sessions):
    db = sessions()
    for i in range(6):
        remember(db, text=f"Rule {i}: keep it plain", from_owner=True)
    for i in range(40):
        remember(db, text=f"Dental clinic lesson {i}")
    found = memory.pick(db, "content_writer", False, "Offer for a dental clinic")
    assert [m.text for m in found if m.from_owner] == [f"Rule {i}: keep it plain" for i in (5, 4, 3)]
    assert found[0].from_owner and len(found) == memory.SHOWN


def test_same_note_twice_and_demo_notes(sessions):
    db = sessions()
    remember(db, text="Say the price early.")
    remember(db, text="Say the price early.")
    remember(db, text="Only in the demo.", demo=True)
    remember(db, text="Not approved yet.", active=False)
    assert [m.text for m in memory.pick(db, "content_writer", False, "price")] == ["Say the price early."]


def test_a_note_stays_on_one_line_and_is_not_endless(sessions):
    engine, _, run_id = start(sessions, plan(("sales_executive", [])), work(actions=[email_action()]), GOOD)
    db, _, (task,) = load(sessions, run_id)
    owner_decision(db, engine, task, "reject", "First point\n- second point\n" + "x" * 1900)
    shown = memory.lines(db.scalars(select(Memory)).all())
    assert "First point - second point" in shown and shown.count("\n") == 0 and len(shown) < memory.LONGEST + 100


def test_database_of_an_earlier_version_gets_the_new_column(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    make_session_factory(url)
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("ALTER TABLE memories DROP COLUMN from_reviewer"))
        c.execute(text("INSERT INTO memories (agent, text, from_owner, active, demo, created_at) VALUES ('ceo', 'Old note', 0, 1, 0, '2026-12-01 10:00:00')"))
    db = make_session_factory(url)()
    assert "from_reviewer" in {c["name"] for c in inspect(engine).get_columns("memories")}
    assert db.scalar(select(Memory)).from_reviewer is False


def test_the_same_lesson_is_kept_once(sessions):
    for _ in range(3):
        start(sessions, plan(("content_writer", [])), work(), BAD, work("A better version of the document"), GOOD, REPORT)
    assert len(sessions().scalars(select(Memory)).all()) == 1
