import shutil
from pathlib import Path

import start

ROOT = Path(__file__).parent.parent


def folder(tmp_path, monkeypatch, *typed):
    shutil.copy(ROOT / ".env.example", tmp_path / ".env.example")
    answers = iter(typed)
    monkeypatch.setattr(start, "HERE", tmp_path)
    monkeypatch.setattr(start.getpass, "getpass", lambda _: next(answers))
    return tmp_path / ".env"


def test_first_start_saves_the_password(tmp_path, monkeypatch):
    file = folder(tmp_path, monkeypatch, "short", 'with"quote', "good-password", "other-password", "good-password", "good-password")
    start.make_settings()
    lines = file.read_text(encoding="utf-8").splitlines()
    assert "OWNER_PASSWORD=good-password" in lines and "SECRET_KEY=" in lines


def test_settings_that_exist_are_left_alone(tmp_path, monkeypatch):
    file = folder(tmp_path, monkeypatch)
    file.write_text("OWNER_PASSWORD=mine\n", encoding="utf-8")
    start.make_settings()
    assert file.read_text(encoding="utf-8") == "OWNER_PASSWORD=mine\n"
