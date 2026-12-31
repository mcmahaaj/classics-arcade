"""Plays a game on the arcade's own TV screen.

The emulator still does the playing. Its window is stripped of its title bar, laid exactly over the screen
opening on the arcade page and tied to the arcade window, so it moves, hides and closes with it and never
shows up as a window of its own. Windows only; only the emulators in TRIM.
"""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes as W
from pathlib import Path

import overlay

# Emulators this has been set up for: (menu bar, status bar) drawn inside their window, at 100% scaling.
TRIM = {"mgba": (22, 0), "project64": (0, 22), "mesen": (25.6, 0), "ares": (20, 24), "melonds": (24.8, 0),
        "dolphin": (0, 0), "pcsx2-qt": (0, 0), "duckstation": (0, 0)}
# What to pass so a game starts straight away and closes without asking "are you sure?".
# The picture should keep the shape it was made for: no Super Game Boy border, and 4:3 for NES and SNES.
ARGS = {"mgba": ["-C", "sgb.borders=0", "-C", "lockAspectRatio=1", "-C", "lockIntegerScaling=0"],
        "mesen": ["--preferences.singleInstance=false",  # or a second start hands over and quits
                  "--video.aspectRatio=Standard"],
        "ares": ["--no-file-prompt"],
        "dolphin": ["-b", "-C", "Dolphin.Interface.ConfirmStop=False", "-C", "Dolphin.Core.SkipNKitWarning=True", "-e"],
        "pcsx2-qt": ["-batch", "-nogui", "--"],
        "duckstation": ["-batch", "-nogui", "--"]}


# These keep their menus on the game window, so they can be uncovered and used while the game runs.
# The others hide their menus while playing; their settings are in the program itself, with no game open.
HAS_MENU = {"mgba", "project64", "mesen", "ares", "melonds"}


def open_program(exe, after=None):
    """Open the emulator by itself, in front; if a game is in `after`, once that has closed."""
    def run():
        if after:
            after.wait()
        program = subprocess.Popen([exe], cwd=os.path.dirname(exe))
        for _ in range(100):
            time.sleep(.1)
            window = main_window(program.pid)
            if window:
                time.sleep(.5)
                return bring_forward(main_window(program.pid) or window)

    threading.Thread(target=run, daemon=True).start()


def kind(exe):
    """Which emulator a program is."""
    name = Path(exe).stem.lower()
    return "duckstation" if name.startswith("duckstation") else name


def quiet(exe):
    """Turn off the "are you sure?" box on closing, for the emulators with no switch for it."""
    if kind(exe) == "pcsx2-qt":
        for home in (Path(exe).parent, Path.home() / "Documents" / "PCSX2"):
            ini = home / "inis" / "PCSX2.ini"
            if ini.is_file():
                text = ini.read_text(encoding="utf-8")
                fixed = re.sub(r"(?m)^ConfirmShutdown\s*=\s*true", "ConfirmShutdown = false", text)
                if fixed != text:
                    ini.write_text(fixed, encoding="utf-8")
    elif kind(exe) == "duckstation" and sys.platform == "win32":
        ini = Path(os.environ.get("LOCALAPPDATA", "")) / "DuckStation" / "settings.ini"
        if ini.is_file():
            text = ini.read_text(encoding="utf-8")
            fixed = re.sub(r"(?m)^ConfirmPowerOff\s*=.*$", "ConfirmPowerOff = false", text)
            if "ConfirmPowerOff" not in text:
                fixed = (text.replace("[Main]\n", "[Main]\nConfirmPowerOff = false\n", 1) if "[Main]\n" in text
                         else text + "\n[Main]\nConfirmPowerOff = false\n")
            if fixed != text:
                ini.write_text(fixed, encoding="utf-8")


# ---- the console's own start-up animation -------------------------------------------------------------
# It lives in the console's BIOS, which you supply. NES, SNES, N64 and Genesis had none.

def boot(exe, system, folders, apply=False):
    """What to pass the emulator so a game starts the way the console did, or None without the files.
    With apply, also make the settings changes the emulator needs for it."""
    def find(*names):
        return next((f / n for f in folders for n in names if (f / n).is_file()), None)

    name = kind(exe)
    if name == "mgba":
        files = {"gb": find("gb_bios.bin", "dmg_boot.bin"), "gbc": find("gbc_bios.bin", "cgb_boot.bin"),
                 "gba": find("gba_bios.bin")}
        if not files.get(system):
            return None
        options = [f"{system}.bios={files[system]}", "useBios=1", "skipBios=0"]
        if system == "gb":
            options.append("sgb.model=DMG")  # the handheld's start-up, not the Super Game Boy's
        return [word for option in options for word in ("-C", option)]
    if name in ("pcsx2-qt", "duckstation"):
        return ["-slowboot"]  # the emulator already holds the BIOS
    if name == "melonds":
        files = {"BIOS9Path": find("bios9.bin"), "BIOS7Path": find("bios7.bin"), "FirmwarePath": find("firmware.bin")}
        ini = Path(exe).parent / "melonDS.toml"
        if not all(files.values()) or not ini.is_file():
            return None
        if apply:
            backup = ini.with_name("melonDS.before-arcade.toml")
            if not backup.exists():
                backup.write_bytes(ini.read_bytes())
            text = ini.read_text(encoding="utf-8")
            for key, path in files.items():
                text = set_toml(text, "DS", key, f'"{path.as_posix()}"')
            text = set_toml(set_toml(text, "Emu", "ExternalBIOSEnable", "true"), "Emu", "DirectBoot", "false")
            ini.write_text(text, encoding="utf-8")
        return []
    if name == "dolphin":
        ipl = find("IPL.bin", "gc-ipl.bin")
        homes = [h for h in (Path(exe).parent / "User", Path.home() / "Documents" / "Dolphin Emulator",
                             Path(os.environ.get("APPDATA", "")) / "Dolphin Emulator") if h.is_dir()]
        if not ipl or not homes:
            return None
        if apply:
            for home in homes:
                target = home / "GC" / "USA" / "IPL.bin"
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(ipl.read_bytes())
        return ["-C", "Dolphin.Core.SkipIPL=False"]
    return None


def set_toml(text, section, key, value):
    """Set one value in a TOML file, adding the section or line if need be."""
    found = re.search(rf"(?ms)^\[{section}\]\n.*?(?=^\[|\Z)", text)
    if not found:
        return text.rstrip("\n") + f"\n\n[{section}]\n{key} = {value}\n"
    body, count = re.subn(rf"(?m)^{key} *=.*$", lambda m: f"{key} = {value}", found[0])
    if not count:
        body = body.replace("\n", f"\n{key} = {value}\n", 1)
    return text[:found.start()] + body + text[found.end():]


def missing(exe):
    """Why a game would get stuck on the emulator's own setup screens, if it would."""
    if kind(exe) == "duckstation" and sys.platform == "win32":
        bios = Path(os.environ.get("LOCALAPPDATA", "")) / "DuckStation" / "bios"
        if bios.is_dir() and not any(f.is_file() and f.stat().st_size == 524288 for f in bios.iterdir()):
            return f"PS1 games need a BIOS file from your own PlayStation. Put it in {bios}"

LOOK_FILE = Path(__file__).parent / "tvlook.json"
DEFAULT_LOOK = {"style": "brown", "cabinet": "#2f6f8f", "trim": "#e8c15a", "name": "CLASSICS ARCADE",
                "speaker": True, "games": True,  # games: play them on the arcade's screen
                "over": False, "fx": list(overlay.PARTS)}  # old-TV effects over games, and which
STYLES = ("brown", "grape", "clear", "custom")


def clean_look(data):
    """Only known settings with sensible values; anything else falls back to the default."""
    look = dict(DEFAULT_LOOK)
    if not isinstance(data, dict):
        return look
    if data.get("style") in STYLES:
        look["style"] = data["style"]
    for key in ("cabinet", "trim"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(data.get(key))):
            look[key] = data[key].lower()
    if isinstance(data.get("name"), str):
        look["name"] = data["name"][:24]
    if isinstance(data.get("fx"), list):
        look["fx"] = [p for p in overlay.PARTS if p in data["fx"]]
    for key in ("speaker", "games", "over"):
        if isinstance(data.get(key), bool):
            look[key] = data[key]
    return look


def load_look():
    try:
        return clean_look(json.loads(LOOK_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return dict(DEFAULT_LOOK)


def save_look(data):
    look = clean_look(data)
    LOOK_FILE.write_text(json.dumps(look, indent=1), encoding="utf-8")
    return look


# ---- Windows plumbing -------------------------------------------------------------------------------

GWL_STYLE, GWLP_HWNDPARENT = -16, -8
WS_FRAME_BITS = 0x00C00000 | 0x00040000  # caption, sizing border
NOSIZE, NOMOVE, NOZORDER, NOACTIVATE, FRAMECHANGED, SHOW = 0x1, 0x2, 0x4, 0x10, 0x20, 0x40

if sys.platform == "win32":
    user, gdi, kernel = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
    ENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    H = ctypes.c_void_p

    def declare(function, result, *args):
        function.restype, function.argtypes = result, args

    declare(user.EnumWindows, W.BOOL, ENUMPROC, W.LPARAM)
    declare(user.EnumChildWindows, W.BOOL, W.HWND, ENUMPROC, W.LPARAM)
    declare(user.FindWindowW, W.HWND, W.LPCWSTR, W.LPCWSTR)
    declare(user.GetClassNameW, ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int)
    declare(user.GetWindowTextW, ctypes.c_int, W.HWND, W.LPWSTR, ctypes.c_int)
    declare(user.GetForegroundWindow, W.HWND)
    declare(user.MonitorFromWindow, H, W.HWND, W.DWORD)
    declare(user.GetMonitorInfoW, W.BOOL, H, H)
    declare(user.GetWindowThreadProcessId, W.DWORD, W.HWND, H)
    declare(user.AttachThreadInput, W.BOOL, W.DWORD, W.DWORD, W.BOOL)
    declare(user.IsWindow, W.BOOL, W.HWND)
    declare(user.IsWindowVisible, W.BOOL, W.HWND)
    declare(user.ShowWindow, W.BOOL, W.HWND, ctypes.c_int)
    declare(user.SetForegroundWindow, W.BOOL, W.HWND)
    declare(user.PostMessageW, W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    declare(user.SetWindowLongPtrW, ctypes.c_ssize_t, W.HWND, ctypes.c_int, ctypes.c_ssize_t)
    declare(user.GetWindowLongPtrW, ctypes.c_ssize_t, W.HWND, ctypes.c_int)
    declare(user.SetWindowPos, W.BOOL, W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT)
    declare(user.SetWindowRgn, ctypes.c_int, W.HWND, H, W.BOOL)
    declare(user.GetWindowRect, W.BOOL, W.HWND, H)
    declare(user.GetClientRect, W.BOOL, W.HWND, H)
    declare(user.ClientToScreen, W.BOOL, W.HWND, H)
    declare(user.GetDpiForWindow, W.UINT, W.HWND)
    declare(user.RegisterHotKey, W.BOOL, W.HWND, ctypes.c_int, W.UINT, W.UINT)
    declare(user.UnregisterHotKey, W.BOOL, W.HWND, ctypes.c_int)
    declare(user.PeekMessageW, W.BOOL, H, W.HWND, W.UINT, W.UINT, W.UINT)
    declare(gdi.CreateRoundRectRgn, H, *([ctypes.c_int] * 6))
    declare(kernel.GetCurrentThreadId, W.DWORD)
    user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # real pixels on scaled displays


def title_of(window):
    text = ctypes.create_unicode_buffer(100)
    user.GetWindowTextW(window, text, 100)
    return text.value


def arcade_window():
    """The window the arcade is showing in: the one in use now, else any with its name."""
    front = user.GetForegroundWindow()
    if front and title_of(front).startswith("Classics Arcade"):
        return front
    return user.FindWindowW("Chrome_WidgetWin_1", "Classics Arcade")


def page_area(window):
    """(left, top) on the desktop of the part of the browser window that shows the page."""
    found = []

    def each(child, _):
        name = ctypes.create_unicode_buffer(60)
        user.GetClassNameW(child, name, 60)
        if name.value == "Chrome_RenderWidgetHostHWND" and user.IsWindowVisible(child):
            found.append(child)
        return True

    user.EnumChildWindows(window, ENUMPROC(each), 0)
    if found:
        rect = W.RECT()
        user.GetWindowRect(found[0], ctypes.byref(rect))
        return rect.left, rect.top


def screen_rect(spot, origin):
    """The page reports its screen opening in page pixels; turn that into desktop pixels."""
    d = spot["dpr"]
    return (origin[0] + round(spot["x"] * d), origin[1] + round(spot["y"] * d),
            round(spot["w"] * d), round(spot["h"] * d))


def clean_spot(data):
    """Numbers only, and a sensible size; None if the page sent anything else."""
    try:
        spot = {key: float(data[key]) for key in ("x", "y", "w", "h", "rx", "ry", "dpr")}
    except (KeyError, TypeError, ValueError):
        return None
    if not (100 <= spot["w"] <= 8000 and 100 <= spot["h"] <= 8000 and .5 <= spot["dpr"] <= 5):
        return None
    spot["covered"] = bool(data.get("covered"))
    return spot


# ---- N64: the picture doesn't stretch with the window, so set its size before starting ----------------

def gliden_ini(exe):
    """Project64's video plugin draws at a fixed size when windowed."""
    plugin = Path(exe).parent / "Plugin"
    return next(iter(plugin.glob("**/GLideN64.ini")), None)


def set_size(ini, width, height):
    text = ini.read_text(encoding="utf-8")
    for key, value in (("windowedWidth", width), ("windowedHeight", height)):
        text = re.sub(rf"(?m)^video\\{key}=.*$", lambda m: f"video\\{key}={value}", text)
    ini.write_text(text, encoding="utf-8")


def restore(exe):
    """Put the video size back to what the player chose."""
    ini = gliden_ini(exe) if Path(exe).stem.lower() == "project64" else None
    saved = ini and ini.with_name("GLideN64.before-tv")
    if saved and saved.exists():
        values = dict(re.findall(r"(?m)^video\\(windowedWidth|windowedHeight)=(\d+)", saved.read_text(encoding="utf-8")))
        if len(values) == 2:
            set_size(ini, values["windowedWidth"], values["windowedHeight"])
        saved.unlink()


def prepare(exe, spot):
    """Before an N64 game starts, ask for a picture the size of the screen it will be shown on."""
    ini = gliden_ini(exe) if kind(exe) == "project64" else None
    if ini:
        saved = ini.with_name("GLideN64.before-tv")
        if not saved.exists():
            saved.write_text(ini.read_text(encoding="utf-8"), encoding="utf-8")
        set_size(ini, round(spot["w"] * spot["dpr"]), round(spot["h"] * spot["dpr"]))


# ---- the game on the screen -------------------------------------------------------------------------

def main_window(pid):
    """The emulator's own window: its biggest visible one."""
    best = [0, None]

    def each(hwnd, _):
        owner, rect = W.DWORD(), W.RECT()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            user.GetClientRect(hwnd, ctypes.byref(rect))
            if rect.right * rect.bottom > best[0]:
                best[:] = [rect.right * rect.bottom, hwnd]
        return True

    user.EnumWindows(ENUMPROC(each), 0)
    return best[1]


def bring_forward(window):
    """Put a window in front and give it the keyboard. Windows refuses this to background programs
    unless they first share input with whichever window has it now."""
    mine = kernel.GetCurrentThreadId()
    other = user.GetWindowThreadProcessId(user.GetForegroundWindow(), None)
    joined = other and other != mine and user.AttachThreadInput(mine, other, True)
    user.SetForegroundWindow(window)
    if joined:
        user.AttachThreadInput(mine, other, False)


def hide_lists(window):
    """Put away a game list the emulator has left lying over the picture (Project64's)."""
    def each(child, _):
        name = ctypes.create_unicode_buffer(40)
        user.GetClassNameW(child, name, 40)
        if name.value == "SysListView32" and user.IsWindowVisible(child):
            user.ShowWindow(child, 0)
        return True

    user.EnumChildWindows(window, ENUMPROC(each), 0)


def covers_monitor(window):
    """Is the arcade filling its whole screen (fullscreen)?"""
    info, rect = (W.DWORD * 10)(40), W.RECT()  # MONITORINFO: size, screen rect, work rect, flags
    user.GetMonitorInfoW(user.MonitorFromWindow(window, 2), info)
    user.GetWindowRect(window, ctypes.byref(rect))
    screen = [ctypes.c_long(v).value for v in info[1:5]]
    # a couple of pixels of grace: Edge's fullscreen window stops one short of the bottom
    return (rect.left <= screen[0] + 2 and rect.top <= screen[1] + 2
            and rect.right >= screen[2] - 2 and rect.bottom >= screen[3] - 2)


def mark_fullscreen(window, on):
    """Tell the taskbar to stay out of the way. Without this it comes back over a fullscreen arcade as soon
    as the game's window has the keyboard. (ITaskbarList2.MarkFullscreenWindow.)"""
    def guid(text):
        value = (ctypes.c_byte * 16)()
        ctypes.oledll.ole32.CLSIDFromString(text, value)
        return value

    ctypes.windll.ole32.CoInitialize(None)
    taskbar = ctypes.c_void_p()
    ctypes.oledll.ole32.CoCreateInstance(guid("{56FDF344-FD6D-11d0-958A-006097C9A090}"), None, 1,
                                         guid("{602D4995-B13A-429b-A66E-1935E44F4317}"), ctypes.byref(taskbar))
    table = ctypes.cast(taskbar, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(table[3])(taskbar)  # HrInit
    ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, W.HWND, W.BOOL)(table[8])(taskbar, window, on)
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(taskbar)  # Release


class Stage:
    """One game being played on the arcade's screen."""

    def __init__(self, process, exe, title, home, spot):
        self.process, self.exe, self.title, self.home, self.spot = process, exe, title, home, spot
        self.name = kind(exe)
        self.trim = TRIM[self.name]
        self.game, self.popped = None, False
        self.ask = False  # Esc was pressed: the page asks before ejecting
        self.escape = False
        threading.Thread(target=self.run, daemon=True).start()

    def playing(self):
        return self.process.poll() is None

    def focus(self):
        if self.game and user.IsWindow(self.game):
            bring_forward(self.game)

    def eject(self):
        if self.game and user.IsWindow(self.game):
            user.PostMessageW(self.game, 0x0010, 0, 0)  # WM_CLOSE, so the emulator saves as usual
            threading.Thread(target=self.give_up, daemon=True).start()
        else:
            self.process.terminate()

    def give_up(self):
        """An emulator that still hasn't closed is stuck, and would leave the arcade waiting."""
        try:
            self.process.wait(15)
        except subprocess.TimeoutExpired:
            self.process.terminate()

    def run(self):
        try:
            for _ in range(1500):  # up to 15 seconds for the window to appear
                if not self.playing():
                    return
                window = main_window(self.process.pid)
                if window:
                    self.follow(window)
                    break
                time.sleep(.01)
            self.process.wait()  # the emulator may save its settings as it closes
        finally:
            restore(self.exe)
            if user.IsWindow(self.home):
                bring_forward(self.home)

    def loaded(self, window):
        """Project64 names the game in its title once it has it; mGBA is ready as soon as it appears."""
        return self.name != "project64" or " - Project64" in title_of(window)

    def follow(self, window):
        # Off to the side while it loads, but not hidden: Project64 only puts its game list away
        # when it can be seen.
        user.SetWindowPos(window, None, -32000, -32000, 0, 0, NOSIZE | NOZORDER | NOACTIVATE)
        for _ in range(200):  # up to 10 seconds
            if not self.playing() or not user.IsWindow(window) or self.loaded(window):
                break
            time.sleep(.05)
        time.sleep(.7)  # let the emulator finish arranging itself
        user.ShowWindow(window, 0)
        style = user.GetWindowLongPtrW(window, GWL_STYLE)
        user.SetWindowLongPtrW(window, GWL_STYLE, style & ~WS_FRAME_BITS)
        user.SetWindowLongPtrW(window, GWLP_HWNDPARENT, self.home)  # part of the arcade: no taskbar button
        self.game, shown, placed, full = window, False, None, False
        sheet, look, checked = None, {}, 0.0
        while self.playing() and user.IsWindow(window):
            if not user.IsWindow(self.home):
                self.eject()  # the arcade was closed
                break
            placed = self.fit(placed)
            hide_lists(window)
            if covers_monitor(self.home) != full:
                full = not full
                mark_fullscreen(window, full)
            wanted = not self.spot["covered"]  # step aside for the settings box
            if wanted != shown:
                user.ShowWindow(window, 8 if wanted else 0)
                if wanted:
                    bring_forward(window)
                shown = wanted
            self.catch_escape(wanted and user.GetForegroundWindow() in (window, self.home))
            if time.monotonic() - checked > .5:  # the effects can be switched while the game runs
                look, checked = load_look(), time.monotonic()
            parts = look["fx"] if look["over"] and wanted and not self.popped else []
            if parts and not sheet:
                sheet = overlay.Sheet(window)
            if sheet:
                sheet.place(self.picture(), parts)
            time.sleep(.05)
        self.catch_escape(False)
        if sheet:
            sheet.close()

    def catch_escape(self, on):
        """While the game is in front, Esc comes to the arcade instead: some emulators quit on it, losing
        anything not yet saved. It is given back the moment something else is in front."""
        if on != self.escape:
            if on:
                self.escape = bool(user.RegisterHotKey(None, 1, 0x4000, 0x1B))  # no repeat, VK_ESCAPE
            else:
                user.UnregisterHotKey(None, 1)
                self.escape = False
        message = W.MSG()
        while user.PeekMessageW(ctypes.byref(message), None, 0x0312, 0x0312, 1):  # WM_HOTKEY
            self.ask = True

    def picture(self):
        """Where the game's picture is on the desktop."""
        origin = page_area(self.home)
        return screen_rect(self.spot, origin) if origin else None

    def fit(self, placed):
        """Put the game's picture exactly over the screen opening and cut off everything around it."""
        origin = page_area(self.home)
        if not origin:
            return placed  # minimised; the game is hidden along with the arcade
        window, client, corner = W.RECT(), W.RECT(), W.POINT()
        user.GetWindowRect(self.game, ctypes.byref(window))
        user.GetClientRect(self.game, ctypes.byref(client))
        user.ClientToScreen(self.game, ctypes.byref(corner))
        scale = (user.GetDpiForWindow(self.game) or 96) / 96
        # popped: the menus come down onto the screen, to be used while the game runs
        menu, status = (0, 0) if self.popped else (round(v * scale) for v in self.trim)
        left, top, w, h = screen_rect(self.spot, origin)
        before_x, before_y = corner.x - window.left, corner.y - window.top + menu
        after_x = window.right - window.left - before_x - client.right
        after_y = window.bottom - window.top - (corner.y - window.top) - client.bottom + status
        want = (left - before_x, top - before_y, w + before_x + after_x, h + before_y + after_y)
        have = (window.left, window.top, window.right - window.left, window.bottom - window.top)
        corners = 0 if self.popped else 2 * self.spot["dpr"]  # rounded corners would bite into a menu
        shape = (before_x, before_y, w, h, round(self.spot["rx"] * corners), round(self.spot["ry"] * corners))
        if want != have:
            user.SetWindowPos(self.game, None, *want, NOZORDER | NOACTIVATE | FRAMECHANGED)
        if shape != placed:
            x, y, w, h, round_x, round_y = shape
            region = gdi.CreateRoundRectRgn(x, y, x + w + 1, y + h + 1, round_x, round_y)
            user.SetWindowRgn(self.game, region, True)  # Windows owns the region from here
        return shape
