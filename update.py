"""In-app updates from GitHub. A release is a higher number in VERSION on the main branch."""
import io
import subprocess
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).parent
REPO = "mcmahaaj/classics-arcade"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
# Belongs to the person running the arcade, so an update never writes here.
KEEP = {"config.json", "covers", "cache", "python", "tvlook.json", "sound.json", "sync.json", "sync-secret.json", "save-backups", "import.json", "import.done.json", "intros", "bios", ".git"}


def fetch(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": "classics-arcade-updater", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def number(text):
    return tuple(int(part) for part in text.strip().split("."))


def current():
    try:
        return (HERE / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"


def check():
    """The newer version on offer, or None (also when offline or GitHub can't be reached)."""
    try:
        latest = fetch(VERSION_URL, 5).decode("ascii").strip()
        return latest if number(latest) > number(current()) else None
    except (OSError, ValueError):
        return None


def install():
    """Bring the app files up to date. Raises with a readable message if it can't."""
    if (HERE / ".git").exists():  # a git copy updates through git, which won't overwrite local edits
        result = subprocess.run(["git", "pull", "--ff-only"], cwd=HERE, capture_output=True, text=True, timeout=120,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError("git pull failed: " + result.stderr.strip()[-200:])
        return
    files = {}
    with zipfile.ZipFile(io.BytesIO(fetch(ZIP_URL, 60))) as archive:
        for info in archive.infolist():
            parts = PurePosixPath(info.filename).parts[1:]  # drop the "classics-arcade-main" folder
            if info.is_dir() or not parts or parts[0].lower() in KEEP:
                continue
            if ".." in parts or any(":" in p or "\\" in p for p in parts):
                raise RuntimeError("The download contains an unsafe file name.")
            files[Path(*parts)] = archive.read(info)
    # Refuse a half-made release before touching anything.
    for name in ("arcade.py", "index.html", "VERSION"):
        if Path(name) not in files:
            raise RuntimeError(f"The download is missing {name}.")
    for name, data in files.items():
        if name.suffix == ".py":
            compile(data, str(name), "exec")
    # VERSION goes last, so an update that stops partway is offered again.
    for name in sorted(files, key=lambda n: n.name == "VERSION"):
        target = HERE / name
        if target.exists() and target.read_bytes() == files[name]:
            continue
        if target.exists():
            backup = HERE / "cache" / "before-update" / name
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(target.read_bytes())
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(files[name])
