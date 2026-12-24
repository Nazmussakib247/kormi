import io

import docx
import pytest
from fastapi.testclient import TestClient

from app import config
from app.ai.demo import DemoLLM
from app.ai.llm import LLMError
from app.db import Company, make_session_factory
from app.main import create_app
from app.office import documents
from app.office.answers import Answer, SearchWords, answer
from app.team.agents import AGENTS
from app.team.tools import Context, use as run_tool
from tests.test_engine import GOOD, REPORT, FakeLLM, load, plan, start, use, work


def pdf(*pages, font="Helvetica"):
    """A small real PDF, written by hand."""
    n = len(pages)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Count {n} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(n))}] >>".encode(),
               f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} >>".encode()]
    for i, text in enumerate(pages):
        content = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode()
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content))
    out, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start_of_table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, start_of_table)


@pytest.fixture
def sessions(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path}/s.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT", services="Websites"))
        db.commit()
    return factory


@pytest.fixture
def owner(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    client = TestClient(create_app(make_session_factory(f"sqlite:///{tmp_path}/o.db"), DemoLLM(delay=0), start_worker=False))
    client.post("/api/login", json={"password": "a good password"})
    return client


def upload(client, name, data, level="team"):
    return client.post("/api/documents/upload", params={"name": name, "level": level}, content=data)


def test_each_kind_of_file_is_read(owner):
    d = upload(owner, "Price list [2026].pdf", pdf("A small website costs 25000 taka.", "Support costs 2000 taka per month.")).json()
    assert (d["name"], d["pages"], d["kind"]) == ("Price list 2026", 2, "pdf")
    text = owner.get(f"/api/documents/{d['id']}").json()["text"]
    assert text[1] == {"mark": "[Price list 2026, page 2]", "text": "Support costs 2000 taka per month."}

    word = docx.Document()
    word.add_paragraph("Refunds are paid within 7 days.")
    table = word.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Deposit", "50 percent"
    word.add_paragraph("The rest is due at the end.")
    out = io.BytesIO()
    word.save(out)
    d = upload(owner, "Refunds.docx", out.getvalue()).json()
    assert owner.get(f"/api/documents/{d['id']}").json()["text"][0]["text"] == "Refunds are paid within 7 days.\nDeposit | 50 percent\nThe rest is due at the end."

    d = upload(owner, "ছুটির নিয়ম.txt", "বছরে ১৪ দিন ছুটি।".encode()).json()
    assert d["name"] == "ছুটির নিয়ম"
    assert upload(owner, "Refunds.md", b"# Another one").json()["name"] == "Refunds 2"


@pytest.mark.parametrize("name, data, message", [
    ("a.exe", b"MZ", "Send a PDF"), ("a.pdf", b"not a pdf", "damaged"), ("a.docx", b"PK nothing", "not a Word file"), ("a.txt", b"", "empty"),
    ("a.txt", "শুভ".encode("utf-16"), "UTF-8"), ("a.txt", b"  \n ", "no text"), ("a.pdf", pdf(""), "scan"), ("a.pdf", pdf("Avgvi bvg", font="SutonnyMJ"), "old Bangla font"),
])
def test_files_that_cannot_be_used_say_why(owner, name, data, message):
    r = upload(owner, name, data)
    assert r.status_code == 422 and message in r.json()["detail"], r.text
    assert owner.get("/api/documents").json() == []


def test_too_large_a_file_is_refused(owner, monkeypatch):
    assert upload(owner, "a.txt", b"x" * (documents.MAX_BYTES + 1)).status_code == 413


def test_long_texts_are_cut_without_losing_anything():
    text = "\n".join(f"Rule {i}. " + "Do this and then that. " * (i % 90) for i in range(60)) + "\n" + "x" * 5000 + "\n" + "বাংলা বাক্য। " * 400
    passages = documents.cut(text)
    assert max(map(len, passages)) <= documents.PASSAGE + 1
    assert "".join("".join(passages).split()) == "".join(text.split())


def fill(sessions, *items):
    with sessions() as db:
        for name, text, level in items:
            documents.add_text(db, name, text, level)
        db.commit()


def test_search_finds_the_right_passage_in_both_languages(sessions):
    fill(sessions, ("Leave", "Everyone gets 14 days of paid leave a year.", "team"), ("Office", "The office opens at 10. Guests leave their name at the desk.", "team"),
         ("Costs", "Travel costs are paid back within a week.", "team"), ("ছুটি", "প্রত্যেকে বছরে ১৪ দিন ছুটি পায়।", "team"), ("বেতন", "বেতন মাসের ৫ তারিখে দেওয়া হয়।", "team"))
    with sessions() as db:
        def first(q):
            found = documents.find(db, q, ("public", "team"))
            return found[0][0] if found else None
        assert first("How many paid leaves per year?") == "[Leave, part 1]"
        assert first("travelling cost") == "[Costs, part 1]"
        assert first("ছুটির দিন কয়টা?") == "[ছুটি, part 1]"
        assert first("বেতনের তারিখ") == "[বেতন, part 1]"
        assert first("quantum physics") is None and first("the of and") is None


def test_agents_only_see_what_they_may(sessions):
    fill(sessions, ("Prices", "The website price is 25000.", "public"), ("Salaries", "The salary price band is 30000.", "management"))
    _, _, run_id = start(sessions, plan(("coo", [])), work(), GOOD, REPORT)
    db, run, (task,) = load(sessions, run_id)
    see = lambda key: run_tool(Context(db, run, task, AGENTS[key]), "search_documents", {"query": "price"})[0]
    assert "Salaries" in see("cfo") and "Salaries" in see("hr_manager")
    for key in ("call_center_agent", "sales_executive", "receptionist", "software_engineer"):
        assert "Prices" in see(key) and "Salaries" not in see(key), key


def test_a_source_that_was_never_read_is_refused(sessions):
    fill(sessions, ("Prices", "The website price is 25000 taka.", "team"))
    real, false = work("The price is 25000 [Prices, part 1]."), work("The price is 25000 [Prices, part 9].")
    look = use("search_documents", query="website price")
    _, _, run_id = start(sessions, plan(("coo", [])), look, false)
    assert "[Prices, part 9] is not a passage you have seen" in load(sessions, run_id)[1].error
    _, _, run_id = start(sessions, plan(("coo", [])), real)
    assert "[Prices, part 1] is not a passage you have seen" in load(sessions, run_id)[1].error
    _, llm, run_id = start(sessions, plan(("coo", [])), look, real, GOOD, REPORT)
    _, run, (task,) = load(sessions, run_id)
    assert run.status == "done" and task.output["document"] == real.document
    assert any("Company documents you can search: Prices" in p for _, _, p in llm.asked)
    reviewer = next(p for role, _, p in llm.asked if role == "reviewer")
    assert "The website price is 25000 taka." in reviewer


def test_answer_shows_where_it_stands(sessions):
    fill(sessions, ("Leave", "Everyone gets 14 days of paid leave a year.", "team"), ("Pay", "Leave is not paid out in salary.", "management"))
    with sessions() as db:
        for bad, message in (("You get 14 days.", "source mark after every fact"), ("14 days [Leave, page 1].", "is not one of the passages")):
            llm = FakeLLM(SearchWords(queries=["annual leave"]), Answer(found=True, answer=bad))
            with pytest.raises(LLMError, match=message):
                answer(db, llm, "How much leave?", ("team",))
        llm = FakeLLM(SearchWords(queries=["annual leave"]), Answer(found=True, answer="14 days [Leave, part 1]."))
        result = answer(db, llm, "How much leave?", ("team",))
    assert result["found"] and result["sources"] == [{"mark": "[Leave, part 1]", "text": "Everyone gets 14 days of paid leave a year."}]
    assert "salary" not in llm.asked[-1][2]


def test_no_passage_means_no_guess(sessions):
    fill(sessions, ("Leave", "Everyone gets 14 days of paid leave a year.", "team"))
    llm = FakeLLM(SearchWords(queries=["moon rocks"]))
    with sessions() as db:
        assert answer(db, llm, "Price of moon rocks?", ("team",))["found"] is False
    assert len(llm.asked) == 1


def test_owner_can_ask_change_and_delete(owner):
    assert "no documents" in owner.post("/api/ask", json={"question": "How much leave?"}).json()["answer"]
    d = upload(owner, "Leave.txt", b"Everyone gets 14 days of paid leave a year. The office opens at ten.").json()
    r = owner.post("/api/ask", json={"question": "How many days of paid leave?"}).json()
    assert r["answer"] == "Everyone gets 14 days of paid leave a year. [Leave, part 1]" and r["demo"] is True
    assert owner.post("/api/ask", json={"question": "Who built the pyramids?"}).json()["found"] is False
    assert owner.patch(f"/api/documents/{d['id']}", json={"level": "public"}).json()["level"] == "public"
    assert owner.delete(f"/api/documents/{d['id']}").status_code == 204 and owner.get("/api/documents").json() == []


def test_signed_out_people_get_nothing(owner):
    owner.post("/api/logout")
    assert owner.get("/api/documents").status_code == 401 and upload(owner, "a.txt", b"hello there").status_code == 401
