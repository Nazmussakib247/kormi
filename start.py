"""Starts Kormi on your own computer. The first start installs what it needs and asks for a password."""
import getpass
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
ADDRESS = "http://localhost:8000"


def answers():
    try:
        with urllib.request.urlopen(ADDRESS + "/health", timeout=2):
            return True
    except OSError:
        return False


def install():
    done = HERE / ".venv" / "installed"
    wanted = (HERE / "requirements.txt").read_text(encoding="utf-8")
    if done.exists() and done.read_text(encoding="utf-8") == wanted:
        return
    print("Installing. This takes a few minutes the first time and needs the internet.")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", str(HERE / ".venv")], check=True)
    subprocess.run([str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", "requirements.txt"], cwd=HERE, check=True)
    done.write_text(wanted, encoding="utf-8")


def make_settings():
    file = HERE / ".env"
    if file.exists():
        return
    print("\nChoose a password for the app. You do not see it while you type.")
    while True:
        password = getpass.getpass("Password: ").strip()
        if len(password) < 8:
            print("Use at least 8 characters.")
        elif any(c in password for c in "\"'#\\"):
            print("Please leave out these characters: \" ' # \\")
        elif password != getpass.getpass("Again: ").strip():
            print("The two are not the same.")
        else:
            break
    example = (HERE / ".env.example").read_text(encoding="utf-8")
    file.write_text(example.replace("OWNER_PASSWORD=\n", f"OWNER_PASSWORD={password}\n", 1), encoding="utf-8")


def open_browser():
    for _ in range(60):
        if answers():
            webbrowser.open(ADDRESS)
            return
        time.sleep(1)


def main():
    if sys.version_info < (3, 12):
        sys.exit("Kormi needs Python 3.12 or newer. Get it from https://www.python.org/downloads/")
    if answers():
        webbrowser.open(ADDRESS)
        sys.exit("Something already runs on port 8000. If it is Kormi, use the page that just opened.")
    install()
    make_settings()
    print(f"\nKormi runs on {ADDRESS}\nKeep this window open. Press Ctrl+C to stop.\n")
    threading.Thread(target=open_browser, daemon=True).start()
    try:
        subprocess.run([str(PYTHON), "run.py"], cwd=HERE)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
