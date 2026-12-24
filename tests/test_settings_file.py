import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def read_config(folder, **values):
    """Load the settings the way a fresh start does, with only these values."""
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT), "SECRET_KEY": "for the test", **values}
    code = "from app import config; print(config.MAP_TILES, config.SMTP_PORT, config.MAX_CALLS_PER_DAY, config.OWNER_PASSWORD, sep='|')"
    done = subprocess.run([sys.executable, "-c", code], cwd=folder, env=env, capture_output=True, text=True, check=True)
    return done.stdout.strip().split("|")


def test_example_has_no_values_and_only_real_names():
    lines = [x for x in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
    assert lines and all(re.fullmatch(r"[A-Z_]+=", x) for x in lines), "put no values in .env.example"
    source = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assert all(f'"{x[:-1]}"' in source for x in lines)


def test_empty_lines_give_the_defaults(tmp_path):
    (tmp_path / ".env").write_text((ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    tiles, port, calls, password = read_config(tmp_path)
    assert tiles.startswith("https://tile.openstreetmap.org/") and (port, calls, password) == ("587", "1000", "")


def test_street_pictures_can_be_switched_off(tmp_path):
    assert read_config(tmp_path, MAP_TILES="none")[0] == ""
