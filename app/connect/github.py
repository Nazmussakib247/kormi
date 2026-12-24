"""Reads one GitHub repository and proposes changes to it. Only ever on a new branch: the owner merges."""

import ast
import json
import logging
import re
import secrets
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import config, settings
from app.db import PullRequest, get_company
from app.team.code_checks import leaked_secret

log = logging.getLogger("kormi.github")
KEYS = ("github_token", "github_repo", "github_branch")
MAX_FILE = 100_000
# The reviewer and the owner have to read all of it.
MAX_CHANGE = 24_000
# Never sent to an AI service and never changed.
SECRET_FILE = re.compile(r"(^|/)(\.env[^/]*|[^/]*\.(pem|key|p12|pfx|keystore)|id_(rsa|ed25519|ecdsa)[^/]*|\.netrc|\.npmrc|\.pypirc)$", re.I)
# Files that run by themselves on GitHub.
AUTOMATIC = re.compile(r"^\.git(hub|modules|attributes)?(/|$)", re.I)
PATH = re.compile(r"[\w.@()\[\]+-][\w .@()\[\]+-]*(/[\w.@()\[\]+-][\w .@()\[\]+-]*)*")


class Edit(BaseModel):
    find: str = Field(min_length=1, max_length=20_000, description="Text exactly as it stands in the file now. It must be there once")
    replace: str = Field(max_length=MAX_FILE)


class FileChange(BaseModel):
    path: str = Field(min_length=1, max_length=200)
    content: str | None = Field(default=None, max_length=MAX_FILE, description="The whole text, only for a new file")
    edits: list[Edit] = Field(default=[], max_length=30, description="Changes to a file that exists")


class Pull(BaseModel):
    title: str = Field(min_length=5, max_length=120)
    body: str = Field(min_length=20, max_length=5000, description="What changes, why, and what was tested and what was not")
    files: list[FileChange] = Field(min_length=1, max_length=10)


class GitHubError(Exception):
    pass


def call(token, method, path, data=None, raw=False):
    """Ask GitHub. With raw=True the answer is the text of a file. A missing thing gives None."""
    headers = {
        "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "kormi",
        "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
    }
    try:
        answer = httpx.request(method, f"{config.GITHUB_URL}/{path}", headers=headers, json=data, timeout=30, follow_redirects=method == "GET")
        if answer.status_code == 404:
            return None
        if answer.is_success:
            return answer.content.decode("utf-8") if raw else answer.json()
        message = str(answer.json().get("message", ""))
    except UnicodeDecodeError:
        raise GitHubError("This file is not text.") from None
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        raise GitHubError(f"GitHub could not be reached ({type(e).__name__}).") from None
    if answer.status_code == 401:
        raise GitHubError("GitHub does not accept this token. It may have expired.")
    if "rate limit" in message.lower():
        raise GitHubError("GitHub's limit for this hour is used up. Try again later.")
    if answer.status_code == 403:
        raise GitHubError("The token may not do this. It needs read and write access to Contents and Pull requests.")
    raise GitHubError(f"GitHub said: {message[:200] or answer.status_code}")


class Repo:
    def __init__(self, token, name, branch):
        self.token, self.name, self.branch = token, name, branch

    def ask(self, method, path, data=None, raw=False):
        return call(self.token, method, f"repos/{self.name}/{path}", data, raw)

    def files(self):
        """Every file on the main branch, as path: entry."""
        tree = self.ask("GET", f"git/trees/{quote(self.branch, safe='')}?recursive=1")
        if tree is None:
            raise GitHubError(f"{self.name} has no branch {self.branch} any more. Connect it again.")
        if tree.get("truncated"):
            raise GitHubError(f"{self.name} has too many files to read.")
        return {e["path"]: e for e in tree["tree"] if e["type"] == "blob"}

    def read(self, path):
        text = self.ask("GET", f"contents/{quote(path)}?ref={quote(self.branch, safe='')}", raw=True)
        if text is None:
            raise GitHubError(f"There is no file {path}.")
        return text


def tidy_repo(text):
    found = re.fullmatch(r"(?:https?://github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?", text.strip())
    if not found:
        raise GitHubError("Write the repository as owner/name.")
    return "/".join(found.groups())


def connect(db, token, repo):
    repo = tidy_repo(repo)
    info = call(token, "GET", f"repos/{repo}")
    if info is None:
        raise GitHubError(f"This token cannot see {repo}. Check the name and the access of the token.")
    if not (info.get("permissions") or {}).get("push"):
        raise GitHubError("This account may read the repository but not write to it.")
    found = Repo(token, info["full_name"], info["default_branch"])
    count = len(found.files())
    for key, value in zip(KEYS, (token, found.name, found.branch)):
        settings.put(db, key, value)
    db.commit()
    return count


def connected(db):
    token, name, branch = (settings.get(db, k) for k in KEYS)
    return Repo(token, name, branch) if token and name else None


def state(db):
    repo = connected(db)
    return {"repo": repo.name, "branch": repo.branch} if repo else {"repo": "", "branch": ""}


def closed(path):
    return bool(SECRET_FILE.search(path) or AUTOMATIC.search(path))


def changed(change, now):
    """The new text of a file. now is the text it has today, or None when it does not exist."""
    if now is None:
        if change.content is None or change.edits:
            raise ValueError(f"{change.path} does not exist, so give its whole text in content and no edits")
        return change.content
    if change.content is not None or not change.edits:
        raise ValueError(f"{change.path} exists, so give edits and no content")
    text = now.replace("\r\n", "\n")
    for edit in change.edits:
        times = text.count(edit.find)
        if times != 1:
            raise ValueError(f"in {change.path} the text to find is there {times} times, but it must be there once: {edit.find[:80]!r}")
        text = text.replace(edit.find, edit.replace)
    if "\r\n" in now:
        text = text.replace("\n", "\r\n")
    if text == now:
        raise ValueError(f"the edits do not change {change.path}")
    return text


def check(db, pull):
    """What is wrong with a proposed change, or an empty string."""
    repo = connected(db)
    if repo is None:
        return "no GitHub repository is connected, so put the code in the document"
    size = sum(len(f.content or "") + sum(len(e.find) + len(e.replace) for e in f.edits) for f in pull.files)
    if size > MAX_CHANGE:
        return f"the change has {size} characters, which is too much for one review. Make a smaller one, at most {MAX_CHANGE}"
    files, seen = repo.files(), set()
    folders = {p.lower() for p in files}
    for change in pull.files:
        path = change.path
        if not PATH.fullmatch(path) or ".." in path.split("/") or "." in path.split("/"):
            return f"{path!r} is not a path inside the repository"
        if closed(path):
            return f"{path} may not be changed from here. It holds secrets or runs by itself on GitHub"
        if path.lower() in seen:
            return f"{path} is in the list twice"
        seen.add(path.lower())
        if path not in files:
            parents = {path.lower().rsplit("/", n)[0] for n in range(path.count("/") + 1)}
            if parents & folders:
                return f"{path} clashes with a file that exists under almost the same name"
        try:
            text = changed(change, repo.read(path) if path in files else None)
            if path.endswith(".py"):
                ast.parse(text)
            if path.endswith(".json"):
                json.loads(text)
        except SyntaxError as e:
            return f"{path} does not run: {e.msg}, line {e.lineno}"
        except ValueError as e:
            return str(e) if str(e).startswith((path, "in ", "the edits")) else f"{path} is not valid: {e}"
        new = change.content if change.content is not None else "\n".join(e.replace for e in change.edits)
        if leaked_secret(new):
            return f"{path}: {leaked_secret(new)}"
    return ""


def propose(db, task_id, pull, demo=False):
    repo = connected(db)
    item = PullRequest(
        task_id=task_id, repo=repo.name if repo else "", branch=f"kormi/task-{task_id}-{secrets.token_hex(3)}",
        title=pull["title"], body=pull["body"], files=pull["files"],
    )
    if demo or repo is None:
        item.status, item.detail = "not_sent", "Demo runs never touch GitHub." if demo else "No repository is connected."
    db.add(item)


def open_pull(repo, item, company):
    """Make the branch and the pull request. Safe to run again when it stopped halfway."""
    if repo.name != item.repo:
        raise GitHubError(f"This change was made for {item.repo}, but {repo.name} is connected now.")
    if repo.ask("GET", f"git/ref/heads/{item.branch}") is None:
        base = repo.ask("GET", f"git/ref/heads/{quote(repo.branch)}")["object"]["sha"]
        files, entries = repo.files(), []
        for f in item.files:
            change = FileChange.model_validate(f)
            try:
                text = changed(change, repo.read(change.path) if change.path in files else None)
            except ValueError as e:
                raise GitHubError(f"The repository changed after this was written: {e}.") from None
            entries.append({"path": change.path, "mode": files.get(change.path, {}).get("mode", "100644"), "type": "blob", "content": text})
        tree = repo.ask("POST", "git/trees", {"base_tree": base, "tree": entries})
        commit = repo.ask("POST", "git/commits", {"message": item.title, "tree": tree["sha"], "parents": [base]})
        repo.ask("POST", "git/refs", {"ref": f"refs/heads/{item.branch}", "sha": commit["sha"]})
    owner = repo.name.split("/")[0]
    found = repo.ask("GET", f"pulls?state=all&head={quote(f'{owner}:{item.branch}')}")
    note = f"\n\n---\nWritten by an AI agent of {company}, reviewed by another agent and approved by the owner. Look through it before you merge."
    made = found[0] if found else repo.ask("POST", "pulls", {"title": item.title, "body": item.body + note, "head": item.branch, "base": repo.branch})
    item.number, item.url, item.status, item.detail = made["number"], made["html_url"], "open", ""


def open_queued(sessions):
    with sessions() as db:
        for item in db.scalars(select(PullRequest).where(PullRequest.status == "queued").order_by(PullRequest.id)).all():
            repo = connected(db)
            try:
                if repo is None:
                    raise GitHubError("No repository is connected.")
                open_pull(repo, item, get_company(db).name)
            except (GitHubError, KeyError, TypeError) as e:
                log.warning("Pull request %s failed: %s", item.id, e)
                item.status, item.detail = "failed", str(e) if isinstance(e, GitHubError) else "GitHub gave an answer that could not be read."
            db.commit()


def refresh(db, item):
    """Look up whether the owner merged or closed it."""
    repo = connected(db)
    if item.status != "open" or repo is None or repo.name != item.repo:
        return
    found = repo.ask("GET", f"pulls/{item.number}")
    if found:
        item.status = "merged" if found.get("merged") else found["state"]
        db.commit()
