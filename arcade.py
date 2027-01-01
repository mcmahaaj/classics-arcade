"""Classics Arcade: a local launcher for your emulators. Standard library only.

Run:  python arcade.py          (opens the arcade in your browser)
Your game files are only read, never moved, renamed or copied.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import unicodedata
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controls
import phonesync
import sound
import tvplayer
import update

HERE = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("ARCADE_CONFIG", HERE / "config.json"))
COVERS = HERE / "covers"
INTROS = HERE / "intros"  # your own boot clips, one per system: gba.mp4, n64.webm ...
CACHE = HERE / "cache"  # games unpacked from zips; emulators may keep saves here too
TOKEN = secrets.token_hex(16)

# id: (name, short, extensions, folder-name hint, emulator exe patterns, suggested emulator)
SYSTEMS = {
    "nes": ("Nintendo (NES)", "NES", ".nes", r"\bnes\b|famicom", ["mesen.exe", "fceux*.exe", "nestopia*.exe", "ares.exe"], "Mesen"),
    "snes": ("Super Nintendo", "SNES", ".sfc .smc", r"snes|super ?nintendo|super ?famicom", ["snes9x*.exe", "bsnes*.exe", "mesen.exe", "ares.exe"], "Snes9x"),
    "n64": ("Nintendo 64", "N64", ".n64 .z64 .v64", r"n64|nintendo ?64", ["project64.exe", "rmg.exe", "simple64*.exe", "ares.exe"], "Project64"),
    "gb": ("Game Boy", "GB", ".gb", r"\bgb\b|game ?boy(?! ?(color|advance))", ["mgba.exe", "sameboy*.exe", "bgb*.exe"], "mGBA"),
    "gbc": ("Game Boy Color", "GBC", ".gbc", r"gbc|game ?boy ?color", ["mgba.exe", "sameboy*.exe", "bgb*.exe"], "mGBA"),
    "gba": ("Game Boy Advance", "GBA", ".gba", r"gba|game ?boy ?advance", ["mgba.exe", "visualboyadvance*.exe"], "mGBA"),
    "nds": ("Nintendo DS", "DS", ".nds", r"\bn?ds\b|nintendo ?ds", ["melonds.exe", "desmume*.exe"], "melonDS"),
    "3ds": ("Nintendo 3DS", "3DS", ".3ds .cia .cci", r"3ds", ["azahar.exe", "citra*.exe", "lime3ds*.exe"], "Azahar"),
    "gc": ("GameCube", "GCN", ".gcm .rvz", r"game ?cube|\bgcn?\b", ["dolphin.exe"], "Dolphin"),
    "wii": ("Wii", "WII", ".wbfs", r"\bwii\b", ["dolphin.exe"], "Dolphin"),
    "genesis": ("Sega Genesis", "GEN", ".gen .smd", r"genesis|mega ?drive", ["fusion.exe", "blastem.exe", "ares.exe"], "ares"),
    "sms": ("Master System", "SMS", ".sms", r"master ?system|\bsms\b", ["fusion.exe", "mesen.exe", "ares.exe"], "ares"),
    "gg": ("Game Gear", "GG", ".gg", r"game ?gear", ["fusion.exe", "mesen.exe", "ares.exe"], "ares"),
    "dc": ("Dreamcast", "DC", ".gdi .cdi", r"dream ?cast", ["flycast.exe", "redream.exe"], "Flycast"),
    "ps1": ("PlayStation", "PS1", ".pbp", r"ps1|psx|playstation(?! ?[234p])", ["duckstation*.exe", "epsxe.exe"], "DuckStation"),
    "ps2": ("PlayStation 2", "PS2", "", r"ps2|playstation ?2", ["pcsx2*.exe"], "PCSX2"),
    "psp": ("PSP", "PSP", ".cso", r"\bpsp\b", ["ppsspp*.exe"], "PPSSPP"),
    "a26": ("Atari 2600", "2600", ".a26", r"atari|2600", ["stella.exe"], "Stella"),
    "pce": ("TurboGrafx-16", "TG16", ".pce", r"turbografx|pc ?engine", ["mesen.exe", "ares.exe"], "ares"),
}
EXT_TO_SYSTEM = {e: s for s, v in SYSTEMS.items() for e in v[2].split()}
DISC_EXTS = {".iso", ".cue", ".chd", ".gdi"}
DISC_SYSTEMS = ["ps2", "psp", "gc", "wii", "dc", "ps1"]
ARCHIVE_EXTS = {".zip", ".7z"}
SKIP_DIRS = {"windows", "$recycle.bin", "system volume information", "windows.old",
             "node_modules", "steamapps", ".git", "appdata"}


# Fan-made games and hacks, by title. Add your own under "fan_made" in config.json.
FAN_MADE = [
    "Pokemon - Emerald Randolocke", "Pokemon - Heart and Soul", "Pokemon Blazed Glazed", "Pokemon Chaos Black",
    "Pokemon Flora", "Pokemon Gaia", "Pokemon SORS", "Pokemon Shiny Gold Sigma", "Pokemon Unbound",
    "Pokemon HeartGold Generations", "The Legend of Zelda - The Sealed Palace",
    "The Legend of Zelda - Voyager of Time", "Paper Mario - The Thousand-Year Door Plus", "Super Mario Eclipse",
]


def is_fan_made(game, extra=()):
    if re.search(r"rom ?hack|\(hack", f"{game['path']} {game['member'] or ''}", re.I):
        return True
    return title_key(game["title"]) in {title_key(t) for t in [*FAN_MADE, *extra]}


def load_config():
    cfg = {"rom_folders": [], "skip_folders": [], "emulators": {}, "emulator_folders": []}
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig")))
    else:
        home = Path.home()
        cfg["rom_folders"] = [str(p) for p in (home / "Downloads", home / "Documents", home / "Desktop",
                                               home / "Games", Path("C:/ROMs"), Path("C:/Emulators"))
                              if p.is_dir()]
        save_config(cfg)
    return cfg


def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def walk(root, max_depth=6, skip=()):
    base = len(Path(root).parts)
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x.lower() not in SKIP_DIRS and x.lower() not in skip]
        if len(Path(d).parts) - base >= max_depth:
            dirs[:] = []
        yield Path(d), files


def find_emulators(cfg):
    """Return {system: exe path}. A path set in config.json always wins."""
    roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
             str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"),
             "C:/Emulators", "C:/Games", str(Path.home() / "Emulators"), *cfg["emulator_folders"]]
    exes = []
    for root in roots:
        if root and os.path.isdir(root):
            for d, files in walk(root, 4):
                exes += [d / f for f in files if f.lower().endswith(".exe") and not NOT_EMULATORS.search(f)]
    found = {}
    for sid, info in SYSTEMS.items():
        override = cfg["emulators"].get(sid)
        if override and os.path.isfile(override):
            found[sid] = override
            continue
        for pattern in info[4]:
            rx = re.compile(re.escape(pattern).replace(r"\*", ".*"), re.I)
            hit = next((e for e in exes if rx.fullmatch(e.name)), None)
            if hit:
                found[sid] = str(hit)
                break
    return found


# ---- searching the whole PC for games and emulators ------------------------------------------------

NOT_EMULATORS = re.compile(r"setup|install|unins|updat", re.I)  # installers share their program's name
# Places that are never somebody's games, on top of SKIP_DIRS.
SYSTEM_DIRS = {"programdata", "$windows.~bt", "$windows.~ws", "msocache", "perflogs", "recovery", "winsxs",
               "__pycache__", "delta games", "site-packages", "windowsapps", "$sysreset", "temp", "tmp"}
CLOUD_ONLY = 0x1000 | 0x400000  # a file that would be downloaded just by opening it


def drives():
    """Every disk in this PC, including plugged-in ones; not network shares or discs."""
    if sys.platform != "win32":
        return [str(Path.home())]
    import ctypes
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    letters = [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]
    return [d for d in letters if ctypes.windll.kernel32.GetDriveTypeW(d) in (2, 3)]


def search_pc(roots, progress=None):
    """Look through `roots` for games and emulators. Reads only.
    Returns the folders holding games, the folders holding emulators, and the number of game files."""
    patterns = [re.compile(re.escape(p).replace(r"\*", ".*"), re.I) for p in {p for v in SYSTEMS.values() for p in v[4]}]
    game_dirs, emulator_dirs, games, looked = set(), set(), 0, 0
    skip = SKIP_DIRS | SYSTEM_DIRS
    for root in roots:
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x.lower() not in skip and not x.startswith(("$", ".")) and "bios" not in x.lower()]
            folder = Path(d)
            if len(folder.parts) > 10 or folder == HERE:
                dirs[:] = []
                continue
            looked += 1
            here = 0
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext == ".exe":
                    if not NOT_EMULATORS.search(f) and any(rx.fullmatch(f) for rx in patterns):
                        emulator_dirs.add(d)
                elif ext == ".zip":
                    try:
                        if not os.stat(folder / f).st_file_attributes & CLOUD_ONLY:
                            here += sum(1 for _ in zip_games(folder / f))
                    except (OSError, AttributeError, RuntimeError, NotImplementedError):
                        pass
                elif ext in EXT_TO_SYSTEM.keys() | DISC_EXTS | {".7z"} and identify(folder / f):
                    try:
                        here += ext in (".cue", ".gdi") or os.path.getsize(folder / f) >= 16 * 1024  # smaller is something else
                    except OSError:
                        pass
            if here:
                game_dirs.add(d)
                games += here
            if progress and looked % 200 == 0:
                progress(looked, games)
    # one folder per game (common with discs): list the folder that holds them all instead
    beside = {}
    for d in game_dirs:
        beside.setdefault(str(Path(d).parent), []).append(d)
    for parent, children in beside.items():
        if len(children) >= 3 and len(Path(parent).parts) > 1 and Path(parent) != Path.home():
            game_dirs = game_dirs.difference(children) | {parent}
    # a folder inside another one on the list is already covered by it (the scan goes a few levels down)
    covered = lambda d: any(str(p) in game_dirs and len(Path(d).parts) - len(p.parts) <= 5 for p in Path(d).parents)
    return sorted(d for d in game_dirs if not covered(d)), sorted(emulator_dirs), games


def remember_found(game_dirs, emulator_dirs):
    """Add what a search turned up to the settings, keeping everything already there."""
    cfg = load_config()
    for key, found in (("rom_folders", game_dirs), ("emulator_folders", emulator_dirs)):
        known = {os.path.normcase(os.path.normpath(p)) for p in cfg[key]}
        cfg[key] += [p for p in found if os.path.normcase(os.path.normpath(p)) not in known]
    save_config(cfg)


def folder_system(folder, allowed):
    """Guess a system from folder names, nearest folder first."""
    for part in reversed(folder.parts):
        for sid in allowed:
            if re.search(SYSTEMS[sid][3], part.replace("_", " "), re.I):
                return sid
    return None


def identify(path):
    ext = path.suffix.lower()
    if ext in EXT_TO_SYSTEM and ext != ".gdi":
        return EXT_TO_SYSTEM[ext]
    if ext in DISC_EXTS:
        return folder_system(path.parent, DISC_SYSTEMS) or ("dc" if ext == ".gdi" else None)
    if ext == ".7z":
        return folder_system(path.parent, list(SYSTEMS))
    return None


def zip_games(path):
    """Yield (member, shown name, system) for every game inside a zip."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except (OSError, zipfile.BadZipFile):
        return
    for info in infos:
        name = info.filename
        if not info.flag_bits & 0x800:  # older zips: names are often UTF-8 without saying so
            try:
                name = name.encode("cp437").decode("utf-8")
            except UnicodeError:
                pass
        ext = Path(name).suffix.lower()
        sid = EXT_TO_SYSTEM.get(ext)
        if ext in (".bin", ".md") and folder_system(path, ["genesis"]):
            sid = "genesis"
        if sid and not info.is_dir():
            yield info.filename, name, sid


def title_key(title):
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


def clean_title(stem):
    stem = stem.replace("Pok\ufffdmon", "Pokemon").replace("\ufffd", "-")  # names damaged by zipping
    title = re.sub(r"[\(\[].*?[\)\]]", "", stem).replace("_s ", "'s ").replace("_", " ")
    title = re.sub(r"\.nkit$|-\d{3}$", "", title.strip())
    title = re.sub(r"\s+", " ", title).strip(" -.")
    m = re.match(r"(.*?), (The|A|An)\b(.*)", title)
    if m:
        title = f"{m[2]} {m[1]}{m[3]}"
    return title or stem


def find_cover(path, system):
    for folder in (COVERS / system, COVERS, path.parent):
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            candidate = folder / (path.stem + ext)
            if candidate.is_file():
                return str(candidate)
    return None


def scan(cfg):
    skip = {x.lower() for x in cfg["skip_folders"]}
    loose, zipped = [], []

    def game(path, sid, name, member=None):
        key = f"{path}|{member or ''}".lower()
        gid = hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:16]
        return {"id": gid, "system": sid, "title": clean_title(Path(name).stem), "file": Path(name).name,
                "path": str(path), "member": member, "cover": find_cover(path.parent / Path(name).name, sid)}

    for root in cfg["rom_folders"]:
        if not os.path.isdir(root):
            continue
        for d, files in walk(root, skip=skip):
            for f in files:
                path = d / f
                ext = path.suffix.lower()
                if ext == ".zip":
                    zipped += [game(path, sid, name, member) for member, name, sid in zip_games(path)]
                elif ext in EXT_TO_SYSTEM.keys() | DISC_EXTS | {".7z"} and path.stem.lower() != "input":
                    sid = identify(path)
                    if sid:
                        loose.append(game(path, sid, f))
    # One cartridge per title and system. Unpacked files win over copies inside zips.
    unique = {}
    for g in loose + zipped:
        unique.setdefault((g["system"], title_key(g["title"])), g)
    return {g["id"]: g for g in unique.values()}


def unpack(game):
    """Return a path the emulator can open, unpacking a zipped game once."""
    if not game["member"]:
        return game["path"]
    folder = CACHE / game["id"]
    target = folder / re.sub(r'[<>:"/\\|?*]', "_", game["file"])
    # Many emulators can't open a path of 260 characters or more, so shorten the name if needed.
    spare = 250 - len(str(folder)) - 1 - len(target.suffix)
    if len(target.stem) > spare:
        target = folder / (target.stem[:max(spare, 8)].rstrip(" .") + target.suffix)
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        with zipfile.ZipFile(game["path"]) as z, z.open(game["member"]) as src, open(partial, "wb") as out:
            shutil.copyfileobj(src, out)
        partial.replace(target)
    return str(target)


def plain(text):
    """Lower case without accents or punctuation, so "Pokemon" finds "Pok\u00e9mon"."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", text)


# Franchise names a title belongs to but doesn't spell out.
SERIES = [(r"dragon warrior", "Dragon Quest"), (r"earthbound|mother 3", "Mother EarthBound"),
          (r"diddy kong", "Donkey Kong"), (r"^yoshi", "Mario"), (r"knuckles", "Sonic"),
          (r"grand theft auto", "GTA"), (r"teenage mutant", "TMNT")]


def series(title):
    return " ".join(name for pattern, name in SERIES if re.search(pattern, title, re.I))


def load_releases():
    """releases.json: {system: {title: "YYYY-MM"}}. Games not listed sort last."""
    try:
        data = json.loads((Path(__file__).parent / "releases.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {(system, plain(title)): date for system, games in data.items() for title, date in games.items()}


def intro(system):
    """Your own boot clip for a system, if you added one."""
    return next((p for p in (INTROS / (system + ext) for ext in (".mp4", ".webm")) if p.is_file()), None)


# ---- a copy of new games for the phone -------------------------------------------------------------

DELTA_SYSTEMS = ("nes", "snes", "n64", "gb", "gbc", "gba", "nds", "genesis")  # what the Delta app can play
PHONE_GAMES = Path.home() / "iCloudDrive" / "Delta Games"  # make this folder to switch the copying on
mirroring = threading.Lock()


def mirror_to_phone(games, folder=PHONE_GAMES):
    """Copy games the phone doesn't have yet into its iCloud Drive folder. Returns how many."""
    copied = 0
    with mirroring:
        if not folder.is_dir():
            return 0
        for game in games:
            if game["system"] not in DELTA_SYSTEMS:
                continue
            into = folder / SYSTEMS[game["system"]][0]
            target = into / re.sub(r'[<>:"/\\|?*]', "_", Path(game["file"]).name)
            if target.exists():
                continue
            partial = target.with_name(target.name + ".part")
            try:
                into.mkdir(exist_ok=True)
                if game["member"]:
                    with zipfile.ZipFile(game["path"]) as z, z.open(game["member"]) as src, open(partial, "wb") as out:
                        shutil.copyfileobj(src, out)
                else:
                    shutil.copyfile(game["path"], partial)
                partial.replace(target)
                copied += 1
            except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
                print(f"Could not copy {game['title']} for the phone: {e}")
                partial.unlink(missing_ok=True)
    return copied


class Library:
    def __init__(self):
        self.lock = threading.Lock()
        self.search = {"running": False}  # the whole-PC search, for the page to follow
        self.playing = {}  # game id -> the emulator running it
        self.stage = None  # the game on the arcade's own screen
        self.rescan()

    def rescan(self):
        with self.lock:
            cfg = load_config()
            self.emulators = find_emulators(cfg)
            self.games = scan(cfg)
            self.folders = cfg["rom_folders"]
            self.fan_made = cfg.get("fan_made", [])
            self.bios = [Path(f) for f in cfg.get("bios_folders", [])] + [HERE / "bios"]
        threading.Thread(target=mirror_to_phone, args=(list(self.games.values()),), daemon=True).start()

    def find_everything(self):
        """Search every drive, then scan what was found. Runs in the background."""
        def run():
            try:
                found = search_pc(drives(), lambda looked, games: self.search.update(looked=looked, games=games))
                remember_found(*found[:2])
                self.search.update(stage="Adding games and box art")
                self.rescan()
                import get_covers  # here, because get_covers imports this file
                if get_covers.get_missing(list(self.games.values()))[0]:
                    self.rescan()
                self.search = {"running": False, "done": True, "total": len(self.games),
                               "emulators": len(set(self.emulators.values())),
                               "needs": sorted({SYSTEMS[g["system"]][5] for g in self.games.values()
                                                if g["system"] not in self.emulators})}
            except Exception as e:  # whatever went wrong, say so in the app
                self.search = {"running": False, "done": True, "error": f"The search failed: {e}"}

        if not self.search["running"]:
            self.search = {"running": True, "looked": 0, "games": 0, "stage": "Searching your drives"}
            threading.Thread(target=run, daemon=True).start()
        return self.search

    def public(self):
        releases = load_releases()
        games = sorted(self.games.values(), key=lambda g: g["title"].lower())
        return {
            "folders": self.folders,
            "systems": {sid: {"name": v[0], "short": v[1], "suggest": v[5],
                              "emulator": Path(self.emulators[sid]).stem if sid in self.emulators else None,
                              "intro": intro(sid) is not None,
                              "boots": sid in self.emulators and tvplayer.boot(self.emulators[sid], sid, self.bios) is not None}
                        for sid, v in SYSTEMS.items()},
            "games": [{"id": g["id"], "system": g["system"], "title": g["title"],
                       "file": g["file"], "cover": bool(g["cover"]),
                       "fan": is_fan_made(g, self.fan_made),
                       # fan-made games have no official release date
                       "released": "" if is_fan_made(g, self.fan_made) else releases.get((g["system"], plain(g["title"])), ""),
                       "series": series(g["title"])} for g in games],
        }

    def launch(self, gid, spot=None):
        game = self.games.get(gid)
        if not game:
            return "That game is not in the library. Try Scan for games."
        exe = self.emulators.get(game["system"])
        if not exe:
            info = SYSTEMS[game["system"]]
            return f"No emulator for {info[0]} yet. Install {info[5]}, then press Scan for games."
        if not os.path.isfile(game["path"]):
            return "The game file has moved. Press Scan for games."
        if gid in self.playing and self.playing[gid].poll() is None:
            return f"{game['title']} is already open. Close it first (Eject Game)."
        name = tvplayer.kind(exe)
        if tvplayer.missing(exe):
            return tvplayer.missing(exe)
        args = [exe]
        if name == "ares" and game["system"] == "genesis":
            args += ["--system", "Mega Drive"]  # a .bin file doesn't say which console it is for
        args += tvplayer.boot(exe, game["system"], self.bios, apply=True) or []
        args += tvplayer.ARGS.get(name, [])  # last: some end with the switch the game file follows
        home = tvplayer.arcade_window() if sys.platform == "win32" else None
        on_screen = bool(spot and home and name in tvplayer.TRIM and tvplayer.load_look()["games"])
        if on_screen and self.stage and self.stage.playing():
            return f"{self.stage.title} is still on. Eject it first."
        tvplayer.prepare(exe, spot) if on_screen else tvplayer.restore(exe)
        tvplayer.quiet(exe)
        controls.keyboard(exe)
        rom = unpack(game)
        link = phonesync.before(exe, rom, game["system"])
        emulator = self.playing[gid] = subprocess.Popen([*args, rom], cwd=os.path.dirname(exe))
        phonesync.after(emulator, link)
        sound.follow(emulator, game["system"])
        if on_screen:
            self.stage = tvplayer.Stage(emulator, exe, game["title"], home, spot)
            self.stage.system = game["system"]
        return None


class Handler(BaseHTTPRequestHandler):
    library = None

    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        host = self.headers.get("Host", "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "local only"})
        url = self.path.split("?")[0]
        if url in ("/", "/safe"):
            page = (HERE / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            page = page.replace("</body>", (HERE / "crt.html").read_text(encoding="utf-8") + "</body>")
            saved = HERE / "import.json"
            if saved.exists():  # lists and settings brought over from another browser, applied once
                data = saved.read_text(encoding="utf-8").replace("<", "\\u003c")
                page = page.replace("<head>", f"<head><script>for (const [k, v] of Object.entries({data})) localStorage[k] ??= v</script>", 1)
                saved.replace(HERE / "import.done.json")
            return self.send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if url == "/icon.ico":
            return self.send(200, (HERE / "icon.ico").read_bytes(), "image/x-icon")
        if url == "/api/library":
            return self.send(200, self.library.public())
        if url == "/api/look":
            return self.send(200, {"saved": tvplayer.LOOK_FILE.exists(), "look": tvplayer.load_look()})
        if url == "/api/find":
            return self.send(200, self.library.search)
        if url == "/api/sync":
            news, phonesync.news[:] = list(phonesync.news), []
            return self.send(200, dict(phonesync.status(), news=news))
        if url == "/api/sound":
            return self.send(200, sound.load())
        if url == "/api/update":
            return self.send(200, {"current": update.current(), "latest": update.check()})
        if url.startswith("/cover/"):
            game = self.library.games.get(url[7:])
            if game and game["cover"]:
                ext = Path(game["cover"]).suffix[1:].lower().replace("jpg", "jpeg")
                return self.send(200, Path(game["cover"]).read_bytes(), "image/" + ext)
        if url.startswith("/intro/") and url[7:] in SYSTEMS and intro(url[7:]):
            clip = intro(url[7:])
            return self.send(200, clip.read_bytes(), "video/" + clip.suffix[1:])
        self.send(404, {"error": "not found"})

    def do_POST(self):
        # The token stops other web pages from launching programs through this server.
        if not self.local() or self.headers.get("X-Arcade-Token") != TOKEN:
            return self.send(403, {"error": "Reload the page and try again."})
        length = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/launch":
            spot, before = tvplayer.clean_spot(data.get("spot")), self.library.stage
            try:
                error = self.library.launch(data.get("id"), spot)
            except (OSError, zipfile.BadZipFile, RuntimeError) as e:
                error = f"Could not start the emulator: {e}"
            return self.send(200, {"error": error, "onScreen": self.library.stage is not before})
        if self.path == "/api/controls":
            stage = self.library.stage
            if stage and stage.playing():
                return self.send(200, {"error": "Eject the game first."})
            pads = controls.devices(self.library.emulators)
            if not data.get("apply"):
                return self.send(200, {"pads": [{"name": p["name"], "guid": p["guid"]} for p in pads]})
            pad = next((p for p in pads if p["guid"] == data.get("guid")), None)
            if not pad:
                return self.send(200, {"error": "That controller is no longer connected."})
            done = controls.apply(self.library.emulators, pad, data.get("letters") is not False)
            return self.send(200, {"error": None, "done": done})
        if self.path == "/api/open":  # an emulator by itself, to set up controllers
            exe = self.library.emulators.get(data.get("system"))
            stage = self.library.stage
            if not exe or (stage and stage.playing()):
                return self.send(200, {"error": "Eject the game first."})
            tvplayer.open_program(exe)
            return self.send(200, {"error": None})
        if self.path == "/api/emulator":  # the Controls & settings button
            stage = self.library.stage
            if not (stage and stage.playing()):
                return self.send(200, {})
            if stage.name in tvplayer.HAS_MENU:
                stage.popped = not stage.popped
                return self.send(200, {"popped": stage.popped})
            if not data.get("confirm"):
                return self.send(200, {"ask": True})
            tvplayer.open_program(stage.exe, stage.process)
            stage.eject()
            return self.send(200, {})
        if self.path in ("/api/stage", "/api/eject"):
            stage = self.library.stage
            if not (stage and stage.playing()):
                return self.send(200, {"playing": None})
            if self.path == "/api/eject":
                stage.eject()
            elif tvplayer.clean_spot(data.get("spot")):
                stage.spot = tvplayer.clean_spot(data["spot"])
                if data.get("focus"):
                    stage.focus()
            ask, stage.ask = stage.ask, False
            return self.send(200, {"playing": stage.title, "system": stage.system, "popped": stage.popped, "ask": ask})
        if self.path == "/api/quit":  # the app window was closed
            self.send(200, {})
            return threading.Thread(target=self.server.shutdown).start()
        if self.path == "/api/sync":
            error = url = None
            if data.get("action") == "switch":
                phonesync.turn(data.get("on") is True)
            elif data.get("action") == "code":
                url = phonesync.start_connect(data.get("key"))
                error = None if url else "That doesn't look like an app key."
                if url:
                    webbrowser.open(url)  # in your own browser, where you sign in to Dropbox
            elif data.get("action") == "connect":
                error = phonesync.finish_connect(data.get("code"))
            elif data.get("action") == "disconnect":
                phonesync.disconnect()
            return self.send(200, dict(phonesync.status(), error=error))
        if self.path == "/api/sound":
            return self.send(200, sound.save(data))
        if self.path == "/api/look":
            return self.send(200, tvplayer.save_look(data))
        if self.path == "/api/find":
            return self.send(200, self.library.find_everything())
        if self.path == "/api/rescan":
            self.library.rescan()
            import get_covers  # here, because get_covers imports this file
            found = get_covers.get_missing(list(self.library.games.values()))[0]
            if found:
                self.library.rescan()
            return self.send(200, dict(self.library.public(), new_covers=found))
        if self.path == "/api/update":
            try:
                update.install()
            except Exception as e:  # whatever went wrong, say so in the app
                return self.send(200, {"error": f"Update failed: {e}"})
            self.send(200, {"error": None})
            self.server.restart = True
            return threading.Thread(target=self.server.shutdown).start()
        self.send(404, {"error": "not found"})


def main():
    port = int(os.environ.get("ARCADE_PORT", 8642))
    url = f"http://127.0.0.1:{port}/"
    COVERS.mkdir(exist_ok=True)
    print("Looking for your games...")
    Handler.library = Library()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Classics Arcade is on at {url}  (close this window to switch it off)")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    server.restart = False
    server.serve_forever()
    if server.restart:  # run the new code in this same window
        server.server_close()
        sys.exit(subprocess.call([sys.executable, str(HERE / "arcade.py"), "--no-browser"]))


if __name__ == "__main__":
    main()
