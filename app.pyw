"""Classics Arcade as an app: its own window and taskbar icon, and no console.

Starts the arcade in the background, opens it in an app window, and switches it off when the
window is closed.
"""
import os
import re
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
URL = f"http://127.0.0.1:{os.environ.get('ARCADE_PORT', 8642)}/"


def fetch(path, **request):
    with urllib.request.urlopen(urllib.request.Request(URL + path, **request), timeout=3) as response:
        return response.read().decode("utf-8")


def running():
    try:
        fetch("api/library")
        return True
    except OSError:
        return False


def browser():
    """A browser that can show a page as its own app window."""
    roots = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for program in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in roots:
            if root and (Path(root) / program).exists():
                return str(Path(root) / program)


def wait_for_close(lock):
    """The browser may restart itself, so watch the file it keeps locked while its window is open."""
    for _ in range(60):
        if lock.exists():
            break
        time.sleep(.5)
    while lock.exists():
        try:
            lock.unlink()  # only works once nothing is using it
        except OSError:
            time.sleep(1)


def main():
    (HERE / "cache").mkdir(exist_ok=True)
    started = not running()
    if started:
        log = open(HERE / "cache" / "app.log", "w")
        subprocess.Popen([sys.executable, str(HERE / "arcade.py"), "--no-browser"], stdout=log, stderr=log)
        for _ in range(240):  # a big library can take a while to scan
            if running():
                break
            time.sleep(.5)
    exe = browser()
    if not exe:
        webbrowser.open(URL)
        return
    profile = HERE / "cache" / "window"
    subprocess.Popen([exe, f"--app={URL}", f"--user-data-dir={profile}", "--no-first-run",
                      "--no-default-browser-check", "--disable-background-mode", "--start-maximized",
                      # the arcade needs no account: stop Edge signing this window in and syncing into it
                      "--disable-sync", "--disable-features=msImplicitSignin",
                      # a controller press doesn't count as a click, so let boot clips play with sound anyway
                      "--autoplay-policy=no-user-gesture-required"])
    if started:  # if the arcade was already on, whoever started it switches it off
        wait_for_close(profile / "lockfile")
        try:
            token = re.search(r'TOKEN = "([^"]+)"', fetch("")).group(1)
            fetch("api/quit", data=b"{}", headers={"X-Arcade-Token": token})
        except (OSError, AttributeError):
            pass


if __name__ == "__main__":
    main()
