"""Keeps in-game saves the same here and in the Delta emulator on a phone.

Delta keeps a copy of each save in Dropbox. Before a game starts, a newer save from the phone is copied over
the one on this PC; after it closes, a newer save from the PC is written into Delta's copy. Whatever gets
overwritten is backed up first. Delta identifies a game by the SHA-1 of its file, so the phone and the PC
need the same game file. Only Delta's existing records are changed; none are ever created.

Sending to the phone also needs the new version number Dropbox gives the file, which only Dropbox's web
service can tell us: that takes a free Dropbox app of your own, connected once in Settings.
"""
import base64
import hashlib
import json
import os
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
STATE = HERE / "sync.json"          # what was last the same on both sides
SECRET = HERE / "sync-secret.json"  # the Dropbox key for this PC; never leaves it
BACKUPS = HERE / "save-backups"
APPLE_EPOCH = 978307200  # Delta counts seconds from 2001
# Consoles whose PC save is the same file Delta keeps, under another name.
SYSTEMS = {"gb": ".sav", "gbc": ".sav", "gba": ".sav", "nds": ".sav", "nes": ".sav", "snes": ".srm"}
lock = threading.RLock()


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def store(path, data):
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def delta_folder():
    """Delta's folder inside Dropbox, if Dropbox is installed and Delta has synced to it."""
    if os.environ.get("ARCADE_DELTA"):
        return Path(os.environ["ARCADE_DELTA"])
    for base in ("LOCALAPPDATA", "APPDATA"):
        info = load(Path(os.environ.get(base, "")) / "Dropbox" / "info.json")
        for account in info.values():
            folder = Path(account.get("path", "")) / "Delta Emulator"
            if folder.is_dir():
                return folder


def save_path(exe, rom, system):
    """Where the emulator keeps this game's battery save."""
    rom = Path(rom)
    if system in ("nes", "snes"):
        if Path(exe).stem.lower() != "mesen":
            return None
        for home in (Path(exe).parent, Path.home() / "Documents" / "MesenCE", Path.home() / "Documents" / "Mesen2"):
            if (home / "settings.json").is_file():
                return home / "Saves" / (rom.stem + SYSTEMS[system])
        return None
    if Path(exe).stem.lower() not in ("mgba", "melonds"):
        return None
    return rom.with_suffix(".sav")


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def file_sha1(path):
    digest = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def backup(game, path, label):
    folder = BACKUPS / game
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{label}-{time.time_ns() % 1000000}{path.suffix or '.sav'}")
    for old in sorted(folder.iterdir())[:-30]:
        old.unlink()


class Link:
    """One game's save on both sides."""

    def __init__(self, exe, rom, system):
        self.ok = False
        folder, local = delta_folder(), system in SYSTEMS and save_path(exe, rom, system)
        if not folder or not local or load(STATE).get("off"):
            return
        self.id = file_sha1(rom)
        self.local = local
        self.record_file = folder / f"GameSave-{self.id}"
        self.remote = folder / f"GameSave-{self.id}-gameSave"
        self.ok = self.record_file.is_file() and self.remote.is_file()

    def look(self):
        """The record, its entry for the save, the phone's bytes and this PC's (None if there is none)."""
        record = json.loads(self.record_file.read_text(encoding="utf-8"))
        entry = next(f for f in record["files"] if f["identifier"] == "gameSave")
        phone = self.remote.read_bytes()
        pc = self.local.read_bytes() if self.local.is_file() else None
        return record, entry, phone, pc

    def compare(self):
        """'same', 'phone' (the phone's is the newer one), 'pc', or a reason nothing can be done."""
        record, entry, phone, pc = self.look()
        n = len(phone)
        # an emulator may tack its clock on the end of the save; that part stays on the PC
        if pc is not None and not n <= len(pc) <= n + 64:
            return "The PC and phone saves are different sizes, so neither was changed."
        body = None if pc is None else pc[:n]
        if body == phone:
            return "same" if entry["sha1Hash"] == sha1(phone) else "pc"  # "pc": finish telling Delta
        if entry["sha1Hash"] != sha1(phone):
            return "Dropbox is still bringing over the phone's save."
        last = load(STATE).get("games", {}).get(self.id)
        if body is None or sha1(body) == last:
            return "phone"
        if entry["sha1Hash"] == last:
            return "pc"
        # both changed since they last matched: the later one wins, and the other is kept in the backups
        phone_time = record["record"].get("modifiedDate", 0) + APPLE_EPOCH
        return "phone" if phone_time > self.local.stat().st_mtime else "pc"

    def remember(self, digest):
        state = load(STATE)
        state.setdefault("games", {})[self.id] = digest
        store(STATE, state)

    def pull(self):
        """Before the game starts. Returns something to tell the player, or None."""
        with lock:
            which = self.compare()
            if which == "same":
                self.remember(sha1(self.remote.read_bytes()))
            elif which == "phone":
                _, _, phone, pc = self.look()
                if pc is not None:
                    backup(self.id, self.local, "pc")
                self.local.parent.mkdir(parents=True, exist_ok=True)
                partial = self.local.with_name(self.local.name + ".part")
                partial.write_bytes(phone + (pc[len(phone):] if pc else b""))
                partial.replace(self.local)
                self.remember(sha1(phone))
                return "Loaded the newer save from your phone."
            elif which != "pc":
                return which

    def push(self):
        """After the game closes. Returns something to tell the player, or None."""
        with lock:
            which = self.compare()
            if which != "pc":
                return None if which in ("same", "phone") else which
            if not connected():
                return "Saved on this PC. Connect Dropbox in Settings to send it to your phone."
            record, entry, phone, pc = self.look()
            body = pc[:len(phone)]
            if body != phone:
                backup(self.id, self.remote, "phone")
                # written into the same file, not swapped in: Delta's tags on the file must survive
                with open(self.remote, "r+b") as f:
                    f.write(body)
                    f.truncate()
            rev = wait_for_upload(self.remote, body)
            if not rev:
                return "Dropbox hasn't finished uploading your save. It will be sent next time."
            backup(self.id, self.record_file, "record")
            entry.update(sha1Hash=sha1(body), size=len(body), versionIdentifier=rev)
            record["record"]["sha1"] = sha1(body)
            record["record"]["modifiedDate"] = self.local.stat().st_mtime - APPLE_EPOCH
            # the record's own sha1Hash is left alone: Delta compares it with a copy we can't write
            with open(self.record_file, "r+b") as f:
                f.write(json.dumps(record, separators=(",", ":")).encode("utf-8"))
                f.truncate()
            self.remember(sha1(body))
            return "Sent your save to your phone."


# ---- what the player is told ------------------------------------------------------------------------

news = []  # messages for the page to show


def tell(text):
    if text:
        news.append(text)


def before(exe, rom, system):
    """Run before a game starts. Returns the link to hand to after(), or None."""
    try:
        link = Link(exe, rom, system)
        if link.ok:
            tell(link.pull())
            return link
    except (OSError, ValueError, KeyError, StopIteration) as e:
        tell(f"Phone sync didn't work this time: {e}")


def after(process, link):
    """Send the save once the emulator has closed and written it."""
    def run():
        process.wait()
        try:
            tell(link.push())
        except (OSError, ValueError, KeyError, StopIteration) as e:
            tell(f"Couldn't send your save to your phone: {e}")

    if link:
        threading.Thread(target=run).start()  # not a daemon: closing the arcade lets it finish


# ---- Dropbox's web service --------------------------------------------------------------------------

def connected():
    return bool(load(SECRET).get("refresh_token"))


def post(url, data, headers):
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())


def token_request(fields):
    return post("https://api.dropboxapi.com/oauth2/token", urllib.parse.urlencode(fields).encode(),
                {"Content-Type": "application/x-www-form-urlencoded"})


pending = {}  # the connection being made


def start_connect(app_key):
    """The page to open on dropbox.com; it shows a code to bring back."""
    app_key = str(app_key).strip()
    if not app_key.isalnum() or not 8 <= len(app_key) <= 40:
        return None
    verifier = secrets.token_urlsafe(64)
    pending.update(key=app_key, verifier=verifier)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return "https://www.dropbox.com/oauth2/authorize?" + urllib.parse.urlencode({
        "client_id": app_key, "response_type": "code", "code_challenge": challenge,
        "code_challenge_method": "S256", "token_access_type": "offline"})


def finish_connect(code):
    """Swap the code for a lasting key. Returns why it failed, or None."""
    if not pending:
        return "Press Get a code first."
    try:
        got = token_request({"grant_type": "authorization_code", "code": str(code).strip(),
                             "client_id": pending["key"], "code_verifier": pending["verifier"]})
        store(SECRET, {"app_key": pending["key"], "refresh_token": got["refresh_token"]})
    except (OSError, ValueError, KeyError):
        return "Dropbox didn't accept that code. Get a new one and try again."


def disconnect():
    SECRET.unlink(missing_ok=True)


def metadata(path):
    saved = load(SECRET)
    access = token_request({"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                            "client_id": saved["app_key"]})["access_token"]
    return post("https://api.dropboxapi.com/2/files/get_metadata", json.dumps({"path": path}).encode(),
                {"Authorization": "Bearer " + access, "Content-Type": "application/json"})


def content_hash(data):
    """Dropbox's fingerprint of a file."""
    size = 4 * 1024 * 1024
    return hashlib.sha256(b"".join(hashlib.sha256(data[i:i + size]).digest() for i in range(0, len(data), size))).hexdigest()


def wait_for_upload(path, data, tries=30):
    """The version Dropbox gave the file, once the Dropbox app has uploaded exactly these bytes."""
    for _ in range(tries):
        try:
            found = metadata("/Delta Emulator/" + path.name)
            if found.get("content_hash") == content_hash(data):
                return found["rev"]
        except (OSError, ValueError, KeyError):
            pass  # offline for a moment; try again
        time.sleep(2)


def status():
    folder = delta_folder()
    return {"found": bool(folder), "on": not load(STATE).get("off"), "connected": connected()}


def turn(on):
    with lock:
        state = load(STATE)
        state["off"] = not on
        store(STATE, state)
