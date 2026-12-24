import json
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import config
from app.ai.demo import DemoLLM
from app.connect import github
from app.connect.github import Edit, FileChange, GitHubError, Pull
from app.db import Company, PullRequest, make_session_factory
from app.main import create_app
from app.team.engine import Action, owner_decision
from tests.test_engine import GOOD, REPORT, load, plan, start, use, work

TOKEN = "github_pat_only_for_the_test"


class Hub:
    """Pretends to be api.github.com, with one repository."""

    def __init__(self):
        self.files = {"app/prices.py": "def price(pages):\n    return 25000\n", "README.md": "# Shop\r\nOpen\r\n", ".env": "KEY=real", "run.sh": "echo hi\n"}
        self.refs, self.trees, self.pulls, self.log = {"main": "c0"}, {}, [], []
        self.push, self.fail = True, None

    def __call__(self, method, url, headers, json=None, timeout=None, follow_redirects=False):
        status, body = self.answer(method, unquote(url.removeprefix("https://api.github.com/")), json, headers)
        self.log.append((method, url))
        kind = {"content": body.encode()} if isinstance(body, str) else {"json": body}
        return httpx.Response(status, request=httpx.Request(method, url), **kind)

    def answer(self, method, path, data, headers):
        if self.fail and self.fail in f"{method} {path}":
            return 500, {"message": "broken"}
        if headers["Authorization"] != f"Bearer {TOKEN}":
            return 401, {"message": "Bad credentials"}
        if path == "repos/nexora/shop":
            return 200, {"full_name": "nexora/shop", "default_branch": "main", "permissions": {"push": self.push}}
        if not path.startswith("repos/nexora/shop/"):
            return 404, {"message": "Not Found"}
        path = path.removeprefix("repos/nexora/shop/")
        if path == "git/trees/main?recursive=1":
            return 200, {"tree": [{"path": p, "type": "blob", "size": len(t), "mode": "100755" if p == "run.sh" else "100644"} for p, t in self.files.items()]}
        if path.startswith("contents/"):
            text = self.files.get(path[9:].split("?")[0])
            return (200, text) if text is not None else (404, {"message": "Not Found"})
        if path.startswith("git/ref/heads/"):
            sha = self.refs.get(path[14:])
            return (200, {"object": {"sha": sha}}) if sha else (404, {"message": "Not Found"})
        if (method, path) == ("POST", "git/trees"):
            assert data["base_tree"] == "c0"
            self.trees["t1"] = data["tree"]
            return 201, {"sha": "t1"}
        if (method, path) == ("POST", "git/commits"):
            assert data["parents"] == ["c0"]
            return 201, {"sha": "c1"}
        if (method, path) == ("POST", "git/refs"):
            self.refs[data["ref"].removeprefix("refs/heads/")] = data["sha"]
            return 201, {}
        if path.startswith("pulls?"):
            return 200, [p for p in self.pulls if path.endswith(p["head"])]
        if (method, path) == ("POST", "pulls"):
            assert data["base"] == "main" and data["head"] in self.refs
            self.pulls.append({**data, "number": 4, "html_url": "https://github.com/nexora/shop/pull/4", "state": "open", "merged": False})
            return 201, self.pulls[-1]
        if path == "pulls/4":
            return 200, self.pulls[0]
        raise AssertionError((method, path))


@pytest.fixture
def hub(monkeypatch):
    h = Hub()
    monkeypatch.setattr(httpx, "request", h)
    return h


@pytest.fixture
def sessions(tmp_path, hub):
    factory = make_session_factory(f"sqlite:///{tmp_path}/g.db")
    with factory() as db:
        db.add(Company(id=1, name="Test IT", services="Websites", auto_send=True))
        db.commit()
        assert github.connect(db, TOKEN, "https://github.com/nexora/shop.git") == 4
    return factory


def pull(*files, title="Charge more for extra pages"):
    files = files or (FileChange(path="app/prices.py", edits=[Edit(find="return 25000", replace="return 25000 + max(pages - 5, 0) * 3000")]),)
    return Pull(title=title, body="Adds a price for each extra page. Tried in the sandbox.", files=list(files))


def change(*files):
    return Action(type="open_pull_request", pull=pull(*files))


def test_from_reading_the_code_to_a_pull_request(sessions, hub):
    engine, llm, run_id = start(sessions, plan(("software_engineer", [])), use("list_code"), use("read_code", path="app/prices.py"), use("run_code", code="print(1)"),
                                work("One small change to the price.", [change()]), GOOD)
    db, run, (task,) = load(sessions, run_id)
    assert (task.status, run.status) == ("waiting_owner", "waiting_owner"), run.error
    assert "return 25000" in llm.asked[3][2] and "nexora/shop" in llm.asked[1][2]
    assert ".env" not in llm.asked[2][2]
    github.open_queued(sessions)
    assert hub.pulls == [], "nothing may reach GitHub before the owner agrees"

    owner_decision(db, engine, task, "approve")
    assert not [m for m, _ in hub.log if m == "POST"]
    github.open_queued(sessions)
    item = sessions().scalar(select(PullRequest))
    assert (item.status, item.number, item.url) == ("open", 4, "https://github.com/nexora/shop/pull/4")
    assert item.branch.startswith("kormi/task-") and hub.refs["main"] == "c0", "main is never touched"
    assert hub.trees["t1"] == [{"path": "app/prices.py", "mode": "100644", "type": "blob", "content": "def price(pages):\n    return 25000 + max(pages - 5, 0) * 3000\n"}]
    assert "approved by the owner" in hub.pulls[0]["body"]
    github.open_queued(sessions)
    assert len(hub.pulls) == 1


def test_code_in_a_pull_request_must_be_tried_first(sessions):
    new = FileChange(path="app/tax.py", content="def tax(x):\n    return x * 0.15\n")
    _, _, run_id = start(sessions, plan(("software_engineer", [])), work("A new file.", [change(new)]))
    assert "run_code" in load(sessions, run_id)[1].error


@pytest.mark.parametrize("file, message", [
    (FileChange(path="../other/file.txt", content="x"), "not a path"),
    (FileChange(path="/etc/passwd", content="x"), "not a path"),
    (FileChange(path="app/./prices.py", content="x"), "not a path"),
    (FileChange(path=".env", edits=[Edit(find="KEY", replace="X")]), "secrets"),
    (FileChange(path="config/server.pem", content="x"), "secrets"),
    (FileChange(path=".github/workflows/test.yml", content="x"), "runs by itself"),
    (FileChange(path="app/prices.py", content="print(1)"), "exists, so give edits"),
    (FileChange(path="app/new.py", edits=[Edit(find="a", replace="b")]), "does not exist"),
    (FileChange(path="app/prices.py", edits=[Edit(find="nothing like this", replace="b")]), "0 times"),
    (FileChange(path="app/prices.py", edits=[Edit(find="p", replace="b")]), "times, but it must be there once"),
    (FileChange(path="app/prices.py", edits=[Edit(find="return 25000", replace="return (")]), "does not run"),
    (FileChange(path="app/prices.py", edits=[Edit(find="25000", replace="25000")]), "do not change"),
    (FileChange(path="APP/prices.py", content="x = 1"), "almost the same name"),
    (FileChange(path="README.md/more.txt", content="x"), "almost the same name"),
    (FileChange(path="data.json", content="{oops"), "not valid"),
    (FileChange(path="app/mail.py", content='password = "hunter2hunter2"'), "secret"),
])
def test_changes_that_are_refused(sessions, file, message):
    with sessions() as db:
        assert message in github.check(db, pull(file))


def test_too_much_for_one_review_is_refused(sessions):
    with sessions() as db:
        assert "too much for one review" in github.check(db, pull(*[FileChange(path=f"docs/{n}.md", content="word " * 3000) for n in range(2)]))


def test_good_changes_pass_and_line_endings_stay(sessions, hub):
    with sessions() as db:
        assert github.check(db, pull(FileChange(path="README.md", edits=[Edit(find="# Shop\nOpen", replace="# Shop\nClosed")]), FileChange(path="docs/new page (1).md", content="Hello"))) == ""
    assert github.changed(FileChange(path="README.md", edits=[Edit(find="Shop\nOpen", replace="Shop\nClosed")]), hub.files["README.md"]) == "# Shop\r\nClosed\r\n"


def queue(sessions, *files):
    with sessions() as db:
        github.propose(db, 1, pull(*files).model_dump(mode="json"))
        db.commit()
    github.open_queued(sessions)
    return sessions().scalar(select(PullRequest))


def test_stopping_halfway_does_not_make_two(sessions, hub):
    hub.fail = "POST repos/nexora/shop/pulls"
    item = queue(sessions, FileChange(path="run.sh", edits=[Edit(find="hi", replace="hello")]))
    assert item.status == "failed" and "GitHub said" in item.detail and hub.trees["t1"][0]["mode"] == "100755"
    hub.fail = None
    with sessions() as db:
        db.get(PullRequest, item.id).status = "queued"
        db.commit()
    github.open_queued(sessions)
    assert sessions().scalar(select(PullRequest)).status == "open" and len(hub.refs) == 2


def test_repository_that_changed_after_the_work(sessions, hub):
    hub.files["app/prices.py"] = "def price(pages):\n    return 30000\n"
    item = queue(sessions)
    assert item.status == "failed" and "changed after this was written" in item.detail and len(hub.refs) == 1


def test_another_repository_is_connected_now(sessions):
    with sessions() as db:
        github.propose(db, 1, pull().model_dump(mode="json"))
        db.commit()
        github.settings.put(db, "github_repo", "nexora/other")
        db.commit()
    github.open_queued(sessions)
    assert "nexora/other is connected now" in sessions().scalar(select(PullRequest)).detail


def test_when_github_is_down_the_goal_waits(sessions, hub):
    hub.fail = "GET"
    _, _, run_id = start(sessions, plan(("software_engineer", [])), use("run_code", code="print(1)"), work("A small change.", [change()]))
    _, run, (task,) = load(sessions, run_id)
    assert run.status == "paused" and "GitHub said" in run.error and task.status == "queued"


def test_connecting(tmp_path, hub, monkeypatch, caplog):
    monkeypatch.setattr(config, "OWNER_PASSWORD", "a good password")
    factory = make_session_factory(f"sqlite:///{tmp_path}/c.db")
    client = TestClient(create_app(factory, DemoLLM(delay=0), start_worker=False))
    client.post("/api/login", json={"password": "a good password"})
    for token, repo, message in (("wrong-token-here", "nexora/shop", "does not accept"), (TOKEN, "nexora/none", "cannot see"), (TOKEN, "just words", "owner/name")):
        r = client.put("/api/github", json={"token": token, "repo": repo})
        assert r.status_code == 422 and message in r.json()["detail"]
    hub.push = False
    assert "not write" in client.put("/api/github", json={"token": TOKEN, "repo": "nexora/shop"}).json()["detail"]
    hub.push = True
    assert client.put("/api/github", json={"token": TOKEN, "repo": "nexora/shop"}).json() == {"repo": "nexora/shop", "branch": "main", "files": 4}
    everything = client.get("/api/connections").text + caplog.text + json.dumps([list(map(str, r)) for r in factory().execute(github.settings.Setting.__table__.select())])
    assert TOKEN not in everything
    with factory() as db:
        github.propose(db, 1, pull().model_dump(mode="json"))
        db.commit()
    github.open_queued(factory)
    hub.pulls[0].update(state="closed", merged=True)
    assert client.post("/api/pulls/1/refresh").json()["status"] == "merged" and client.get("/api/pulls").json()[0]["status"] == "merged"
    assert client.post("/api/pulls/1/retry").status_code == 409
    client.delete("/api/github")
    assert client.get("/api/connections").json()["github"]["repo"] == ""


def test_demo_never_touches_github(sessions, hub):
    before = len(hub.log)
    with sessions() as db:
        github.propose(db, 1, pull().model_dump(mode="json"), demo=True)
        db.commit()
    github.open_queued(sessions)
    assert sessions().scalar(select(PullRequest)).status == "not_sent" and len(hub.log) == before


def test_network_error_does_not_show_the_token(monkeypatch):
    def broken(*a, **k):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(httpx, "request", broken)
    with pytest.raises(GitHubError, match="could not be reached") as e:
        github.call(TOKEN, "GET", "repos/a/b")
    assert TOKEN not in str(e.value)
