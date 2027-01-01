"""Map a controller into every emulator in one go.

SDL (the library the emulators themselves use, borrowed from PCSX2, DuckStation or ares) says which
raw button or axis each control on the pad is, and that is written into each emulator's settings.
The first time a settings file is changed, a copy is left beside it as *.before-arcade-controls.

    python controls.py --list <SDL3.dll>     connected game controllers, as JSON
    python controls.py --dinput              the same pads as DirectInput sees them (Project64)
"""
import ctypes as C
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

HOME = Path.home()
APPDATA = Path(os.environ.get("APPDATA", HOME))
LOCAL = Path(os.environ.get("LOCALAPPDATA", HOME))
NO_WINDOW = 0x08000000


# ---- what is plugged in --------------------------------------------------------------------------

def list_sdl(dll):
    sdl = C.CDLL(dll)
    sdl.SDL_Init.restype = C.c_bool
    sdl.SDL_Init(C.c_uint32(0x2200))
    sdl.SDL_GetJoysticks.restype = C.POINTER(C.c_uint32)
    sdl.SDL_GetGamepadMappingForID.restype = C.c_char_p
    sdl.SDL_GetJoystickNameForID.restype = C.c_char_p
    sdl.SDL_GetJoystickPathForID.restype = C.c_char_p

    class GUID(C.Structure):
        _fields_ = [("data", C.c_ubyte * 16)]

    sdl.SDL_GetJoystickGUIDForID.restype = GUID
    for _ in range(20):  # devices take a moment to show up
        sdl.SDL_PumpEvents()
        sdl.SDL_Delay(50)
    count = C.c_int()
    ids = sdl.SDL_GetJoysticks(C.byref(count))
    pads = []
    for i in range(count.value):
        mapping = sdl.SDL_GetGamepadMappingForID(ids[i])
        if not mapping:  # a keyboard or mouse posing as a joystick
            continue
        pads.append({"name": (sdl.SDL_GetJoystickNameForID(ids[i]) or b"Controller").decode("utf-8", "replace"),
                     "guid": bytes(sdl.SDL_GetJoystickGUIDForID(ids[i]).data).hex(),
                     "xinput": (sdl.SDL_GetJoystickPathForID(ids[i]) or b"").startswith(b"XInput"),
                     "mapping": mapping.decode("utf-8", "replace")})
    return pads


class Guid(C.Structure):
    _fields_ = [("a", C.c_uint32), ("b", C.c_uint16), ("c", C.c_uint16), ("d", C.c_ubyte * 8)]

    def text(self):
        return "{%s}" % str(uuid.UUID(bytes_le=bytes(self))).upper()


def list_dinput():
    """[{guid, vid, pid, name}] for each game controller DirectInput knows."""
    class Instance(C.Structure):
        _fields_ = [("size", C.c_uint32), ("instance", Guid), ("product", Guid), ("type", C.c_uint32),
                    ("instance_name", C.c_wchar * 260), ("product_name", C.c_wchar * 260),
                    ("ff", Guid), ("page", C.c_uint16), ("usage", C.c_uint16)]

    iid = Guid.from_buffer_copy(uuid.UUID("BF798031-483A-4DA2-AA99-5D64ED369700").bytes_le)
    kernel = C.windll.kernel32
    kernel.GetModuleHandleW.restype = C.c_void_p
    create = C.windll.dinput8.DirectInput8Create
    create.argtypes = [C.c_void_p, C.c_uint32, C.c_void_p, C.c_void_p, C.c_void_p]
    di = C.c_void_p()
    if create(kernel.GetModuleHandleW(None), 0x0800, C.byref(iid), C.byref(di), None) != 0:
        return []
    found = []
    callback_type = C.WINFUNCTYPE(C.c_int, C.POINTER(Instance), C.c_void_p)

    def seen(info, _):
        device = info.contents
        found.append({"guid": device.instance.text(), "vid": device.product.a & 0xFFFF,
                      "pid": device.product.a >> 16, "name": device.product_name})
        return 1

    table = C.cast(di, C.POINTER(C.POINTER(C.c_void_p))).contents
    enum_devices = C.WINFUNCTYPE(C.c_long, C.c_void_p, C.c_uint32, callback_type, C.c_void_p,
                                 C.c_uint32)(table[4])
    enum_devices(di, 4, callback_type(seen), None, 1)  # game controllers that are attached
    return found


def ask(*args):
    """Run one of the lists in a fresh process, so it sees what is plugged in right now."""
    python = sys.executable.replace("pythonw.exe", "python.exe")
    out = subprocess.run([python, "-B", __file__, *args], capture_output=True, text=True, timeout=30,
                         creationflags=NO_WINDOW)
    return json.loads(out.stdout or "[]")


def devices(emulators):
    for exe in emulators.values():
        dll = Path(exe).with_name("SDL3.dll")
        if dll.exists():
            pads = ask("--list", str(dll))
            return sorted(pads, key=lambda p: not p["xinput"])  # the standard Windows pad first
    return []


# ---- the layout ----------------------------------------------------------------------------------

def parse(mapping):
    """'a:b0,dpup:h0.1,leftx:a0' -> {'a': ('b', 0), 'dpup': ('h', 0, 1), 'leftx': ('a', 0)}"""
    out = {}
    for part in mapping.split(",")[2:]:
        name, _, raw = part.partition(":")
        if m := re.fullmatch(r"b(\d+)", raw):
            out[name] = ("b", int(m[1]))
        elif m := re.fullmatch(r"h(\d+)\.(\d+)", raw):
            out[name] = ("h", int(m[1]), int(m[2]))
        elif m := re.fullmatch(r"[+-]?a(\d+)~?", raw):
            out[name] = ("a", int(m[1]))
    return out


def faces(letters):
    """Which pad button (SDL's a=bottom, b=right, x=left, y=top) plays each Nintendo A, B, X and Y."""
    return ({"A": "a", "B": "b", "X": "x", "Y": "y"} if letters
            else {"A": "b", "B": "a", "X": "y", "Y": "x"})  # where the button sat on the console


DPAD = {"Up": "dpup", "Down": "dpdown", "Left": "dpleft", "Right": "dpright"}


def backup(path):
    path = Path(path)
    copy = path.with_name(path.name + ".before-arcade-controls")
    if path.exists() and not copy.exists():
        shutil.copy2(path, copy)


def set_ini(path, section, values):
    """Set keys in one [section], keeping everything else. A list value writes one line per item."""
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    lines = text.splitlines()
    head = f"[{section}]"
    if head not in [l.strip() for l in lines]:
        lines += ["", head]
    start = [l.strip() for l in lines].index(head) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines))
    kept = [l for l in lines[start:end] if l.split("=", 1)[0].strip() not in values]
    while kept and not kept[-1].strip():
        kept.pop()
    new = [f"{key} = {item}" for key, value in values.items()
           for item in (value if isinstance(value, list) else [value])]
    lines[start:end] = kept + new + [""]
    backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---- one writer per emulator ---------------------------------------------------------------------

def mgba(exe, pad, m, letters):
    path = Path(exe).with_name("config.ini") if Path(exe).with_name("portable.ini").exists() \
        else APPDATA / "mGBA" / "config.ini"
    want = faces(letters)
    keys = {"keyA": want["A"], "keyB": want["B"], "keyL": "leftshoulder", "keyR": "rightshoulder",
            "keySelect": "back", "keyStart": "start"}
    values = {key: m[name][1] for key, name in keys.items() if m.get(name, ("",))[0] == "b"}
    for index, (way, name) in enumerate(DPAD.items()):
        raw = m.get(name)
        if raw and raw[0] == "h":
            values[f"hat{raw[1]}{way}"] = {"Up": 6, "Down": 7, "Left": 5, "Right": 4}[way]
            values[f"key{way}"] = -1
        elif raw and raw[0] == "b":
            values[f"key{way}"] = raw[1]
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    # a saved profile for a pad wins over the general section, so the Xbox-style ones are set too
    profiles = re.findall(r"^\[((?:gb|gba)\.input-profile\.(?:[0-9a-f]{8}5e04[0-9a-f]+|Xbox[^\]]*))\]",
                          text, re.M)
    for section in ["gba.input.SDLB", "gb.input.SDLB", *profiles]:
        set_ini(path, section, values)
    if m.get("righttrigger", ("",))[0] == "a":
        mgba_trigger(path.parent, m["righttrigger"][1], {*XBOX_PADS, pad["name"]})


def melonds(exe, pad, m, letters):
    path = Path(exe).with_name("melonDS.toml")
    if not path.exists():
        path = APPDATA / "melonDS" / "melonDS.toml"

    def code(name):
        raw = m.get(name)
        if not raw:
            return -1
        if raw[0] == "b":
            return raw[1]
        if raw[0] == "h":
            return 0x100 | raw[2] | raw[1] << 4
        return 0xFFFF | 0x10000 | 2 << 20 | raw[1] << 24  # a trigger

    want = faces(letters)
    values = {key: code(name) for key, name in
              {**want, "L": "leftshoulder", "R": "rightshoulder", "Start": "start",
               "Select": "back", **DPAD}.items()}
    values["HK_FastForwardToggle"] = code("righttrigger")
    set_ini(path, "Instance0.Joystick", values)
    set_ini(path, "Instance0", {"JoystickID": 0})


def mesen(exe, pad, m, letters):
    if not pad["xinput"]:
        raise ValueError("Mesen needs an Xbox-style pad")
    path = Path(exe).with_name("settings.json")
    if not path.exists():
        path = next((p for p in (HOME / "Documents" / d / "settings.json" for d in ("MesenCE", "Mesen2"))
                     if p.exists()), None)
    if not path:
        raise ValueError("open Mesen once first")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    # Mesen's numbers for XInput pad 1
    code = {"a": 4109, "b": 4110, "x": 4111, "y": 4112, "leftshoulder": 4105, "rightshoulder": 4106,
            "dpup": 4097, "dpdown": 4098, "dpleft": 4099, "dpright": 4100, "start": 4101, "back": 4102}
    want = faces(letters)
    common = {**{key: code[name] for key, name in DPAD.items()},
              "Start": code["start"], "Select": code["back"], "A": code[want["A"]], "B": code[want["B"]]}
    extra = {"X": code[want["X"]], "Y": code[want["Y"]], "L": code["leftshoulder"], "R": code["rightshoulder"]}
    backup(path)
    for system, values in (("Nes", common), ("Snes", {**common, **extra})):
        port = data.get(system, {}).get("Port1")
        if port:
            port.setdefault("Mapping1", {}).update(values)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def playstation(path, pad, names):
    """PCSX2 and DuckStation share a format. Keyboard keys stay; the pad is added for slots 0 to 3,
    since the number it gets depends on what else is plugged in."""
    south, east, west, north = names
    binds = {"Up": "DPadUp", "Right": "DPadRight", "Down": "DPadDown", "Left": "DPadLeft",
             "Triangle": north, "Circle": east, "Cross": south, "Square": west,
             "Select": "Back", "Start": "Start", "L1": "LeftShoulder", "R1": "RightShoulder",
             "L2": "+LeftTrigger", "R2": "+RightTrigger", "L3": "LeftStick", "R3": "RightStick",
             "LUp": "-LeftY", "LDown": "+LeftY", "LLeft": "-LeftX", "LRight": "+LeftX",
             "RUp": "-RightY", "RDown": "+RightY", "RLeft": "-RightX", "RRight": "+RightX"}
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    section = re.search(r"^\[Pad1\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    keyboard = {}
    for line in (section[1] if section else "").splitlines():
        key, _, value = (s.strip() for s in line.partition("="))
        if key in binds and value.startswith("Keyboard/"):
            keyboard.setdefault(key, []).append(value)
    set_ini(path, "Pad1", {key: keyboard.get(key, []) + [f"SDL-{n}/{button}" for n in range(4)]
                           for key, button in binds.items()})
    set_ini(path, "InputSources", {"SDL": "true"})


def pcsx2(exe, pad, m, letters):
    path = Path(exe).with_name("inis") / "PCSX2.ini"
    if not path.exists():
        path = HOME / "Documents" / "PCSX2" / "inis" / "PCSX2.ini"
    playstation(path, pad, ("FaceSouth", "FaceEast", "FaceWest", "FaceNorth"))


def duckstation(exe, pad, m, letters):
    path = Path(exe).with_name("settings.ini")
    if not path.exists():
        path = LOCAL / "DuckStation" / "settings.ini"
    playstation(path, pad, ("A", "B", "X", "Y"))


def dolphin(exe, pad, m, letters):
    folder = Path(exe).with_name("User") / "Config" if Path(exe).with_name("portable.txt").exists() \
        else APPDATA / "Dolphin Emulator" / "Config"
    if pad["xinput"]:
        device = "XInput/0/Gamepad"
        a, b, x, y, z = "`Button A`", "`Button B`", "`Button X`", "`Button Y`", "`Shoulder R`"
    else:
        device = f"SDL/0/{pad['name']}"
        a, b, x, y, z = "`Button S`", "`Button E`", "`Button W`", "`Button N`", "`Shoulder R`"
    values = {"Device": device, "Buttons/A": a, "Buttons/B": b, "Buttons/X": x, "Buttons/Y": y,
              "Buttons/Z": z, "Buttons/Start": "Start",
              "Triggers/L": "`Trigger L`", "Triggers/R": "`Trigger R`",
              "Triggers/L-Analog": "`Trigger L`", "Triggers/R-Analog": "`Trigger R`",
              "D-Pad/Up": "`Pad N`", "D-Pad/Down": "`Pad S`", "D-Pad/Left": "`Pad W`",
              "D-Pad/Right": "`Pad E`"}
    for stick, side in (("Main Stick", "Left"), ("C-Stick", "Right")):
        values.update({f"{stick}/Up": f"`{side} Y+`", f"{stick}/Down": f"`{side} Y-`",
                       f"{stick}/Left": f"`{side} X-`", f"{stick}/Right": f"`{side} X+`"})
    values.update({control: with_key(values.get(control), key) for control, key in GC_KEYS.items()})
    set_ini(folder / "GCPadNew.ini", "GCPad1", values)
    set_ini(folder / "Dolphin.ini", "Core", {"SIDevice0": 6})  # a standard controller in port 1


def project64(exe, pad, m, letters):
    if not pad["xinput"]:
        raise ValueError("Project64 needs an Xbox-style pad")
    vidpid = (int.from_bytes(bytes.fromhex(pad["guid"][8:12]), "little"),
              int.from_bytes(bytes.fromhex(pad["guid"][16:20]), "little"))
    found = ask("--dinput")
    match = next((d for d in found if (d["vid"], d["pid"]) == vidpid), None) or \
        next((d for d in found if d["vid"] == 0x045E), None)
    if not match:
        raise ValueError("Windows' older input system does not see the pad")
    g = match["guid"]
    # "offset state type": DirectInput button number; axis (X0 Y1 Z2 Rx3 Ry4, state 1 = positive);
    # or POV hat (state 0 up, 1 right, 2 down, 3 left). The two triggers share the Z axis.
    values = {"ButtonA": "00 0 1", "ButtonB": "01 0 1" if letters else "02 0 1",
              "ButtonL": "04 0 1", "ButtonR": "05 0 1", "ButtonStart": "07 0 1", "ButtonZ": "02 1 2",
              "AnalogUp": "01 0 2", "AnalogDown": "01 1 2", "AnalogLeft": "00 0 2", "AnalogRight": "00 1 2",
              "CButtonUp": "04 0 2", "CButtonDown": "04 1 2", "CButtonLeft": "03 0 2",
              "CButtonRight": "03 1 2", "DPadUp": "08 0 3", "DPadRight": "08 1 3",
              "DPadDown": "08 2 3", "DPadLeft": "08 3 3"}
    path = Path(exe).with_name("Config") / "Project64.cfg"
    backup(path)
    # latin-1 hands every byte back unchanged; Project64 doesn't write this file as UTF-8
    text = path.read_bytes().decode("latin-1") if path.exists() else ""
    block = "[Input-Controller 1]\n" + "".join(f"{k}={g} {v}\n" for k, v in sorted(values.items()))
    pattern = re.compile(r"^\[Input-Controller 1\]\r?\n(?:(?!\[).*\r?\n?)*", re.M)
    text = pattern.sub(lambda _: block + "\n", text) if pattern.search(text) else text + "\n" + block
    path.write_bytes(text.encode("latin-1"))


def ares(exe, pad, m, letters):
    path = Path(exe).with_name("settings.bml")
    if not path.exists():
        path = LOCAL / "ares" / "settings.bml"
    if not path.exists():
        raise ValueError("open ares once first")
    mine = ask("--list", str(Path(exe).with_name("SDL3.dll")))  # ares names pads with its own SDL
    seen = next((p for p in mine if p["xinput"] == pad["xinput"] and p["name"] == pad["name"]), pad)
    m, ident = parse(seen["mapping"]), f"{seen['guid']}/0"

    def bind(name, way=None):
        """identity/slot/group/input[/Lo|Hi]; groups are 0 axis, 1 hat, 3 button."""
        raw = m.get(name)
        if not raw:
            return ""
        if raw[0] == "b":
            return f"{ident}/3/{raw[1]}"
        if raw[0] == "h":  # each hat is an x and a y input
            vertical = raw[2] in (1, 4)
            return f"{ident}/1/{raw[1] * 2 + vertical}/{'Lo' if raw[2] in (1, 8) else 'Hi'}"
        return f"{ident}/0/{raw[1]}/{way or 'Hi'}"

    binds = {"Pad.Up": bind("dpup"), "Pad.Down": bind("dpdown"), "Pad.Left": bind("dpleft"),
             "Pad.Right": bind("dpright"), "Select": bind("back"), "Start": bind("start"),
             "A..South": bind("a"), "B..East": bind("b"), "X..West": bind("x"), "Y..North": bind("y"),
             "L-Bumper": bind("leftshoulder"), "R-Bumper": bind("rightshoulder"),
             "L-Trigger": bind("lefttrigger"), "R-Trigger": bind("righttrigger"),
             "L-Stick..Click": bind("leftstick"), "R-Stick..Click": bind("rightstick"),
             "L-Up": bind("lefty", "Lo"), "L-Down": bind("lefty", "Hi"),
             "L-Left": bind("leftx", "Lo"), "L-Right": bind("leftx", "Hi"),
             "R-Up": bind("righty", "Lo"), "R-Down": bind("righty", "Hi"),
             "R-Left": bind("rightx", "Lo"), "R-Right": bind("rightx", "Hi")}
    lines, inside = path.read_text(encoding="utf-8-sig").splitlines(), False
    for i, line in enumerate(lines):
        if not line.startswith(" "):
            inside = line.strip() == "VirtualPad1"
        elif inside:
            key = line.strip().split(":", 1)[0]
            if key in binds:
                rest = (line.strip().partition(":")[2].strip().split(";") + ["", "", ""])[1:3]
                lines[i] = f"  {key}: {';'.join([binds[key], *rest])}"
    backup(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---- the keyboard --------------------------------------------------------------------------------
# One layout everywhere, the one PCSX2 and DuckStation already start with: WASD moves, IJKL are the
# four face buttons where they sit on a pad, Q and E the shoulders, Enter Start, Backspace Select.

PAD_KEYS = {"Up": "W", "Down": "S", "Left": "A", "Right": "D", "A": "L", "B": "K", "X": "I", "Y": "J",
            "L": "Q", "R": "E", "Start": "Enter", "Select": "Backspace"}


# The handhelds (GB, GBC, GBA, DS, 3DS) have their own: the face buttons are on the arrow keys.
HANDHELD_KEYS = {"Up": "W", "Down": "S", "Left": "A", "Right": "D",
                 "Y": "UpArrow", "X": "LeftArrow", "A": "DownArrow", "B": "RightArrow",
                 "L": "Q", "R": "E", "Start": "C", "Select": "Z"}
QT_ARROWS = {"LeftArrow": 16777234, "UpArrow": 16777235, "RightArrow": 16777236, "DownArrow": 16777237}


def qt_code(key):
    return QT_ARROWS.get(key) or ord(key)


# Fast forward, on the handhelds: Tab or the right trigger switches it on, and again switches it off.
QT_TAB = 16777217
XBOX_PADS = ("Xbox 360 Controller", "Xbox One Game Controller", "Xbox Series X Controller")


def trigger_code(axis):  # how melonDS writes a trigger
    return 0xFFFF | 0x10000 | 2 << 20 | axis << 24


def mgba_trigger(folder, axis, pads=XBOX_PADS):
    """mGBA keeps a set for each named pad, which wins over the general one. Its own default for the
    right trigger is fast forward only while held, so that one is emptied."""
    for section in ["shortcutAxis", *(f"shortcutProfileAxis.{quote(name)}" for name in pads)]:
        set_ini(folder / "qt.ini", section, {"fastForward": f"+{axis}", "holdFastForward": ""})


def mgba_keys(exe):
    path = Path(exe).with_name("config.ini") if Path(exe).with_name("portable.ini").exists() \
        else APPDATA / "mGBA" / "config.ini"
    values = {f"key{name}": qt_code(key) for name, key in HANDHELD_KEYS.items() if name not in ("X", "Y")}
    for section in ("gba.input.QT_K", "gb.input.QT_K"):
        set_ini(path, section, values)
    set_ini(path.with_name("qt.ini"), "shortcutKey", {"fastForward": "Tab", "holdFastForward": ""})
    mgba_trigger(path.parent, 5)  # the right trigger of an Xbox-style pad


def melonds_keys(exe):
    path = Path(exe).with_name("melonDS.toml")
    if not path.exists():
        path = APPDATA / "melonDS" / "melonDS.toml"
    set_ini(path, "Instance0.Keyboard", {**{name: qt_code(key) for name, key in HANDHELD_KEYS.items()},
                                         "HK_FastForwardToggle": QT_TAB})
    set_ini(path, "Instance0.Joystick", {"HK_FastForwardToggle": trigger_code(5)})


def mesen_keys(exe):
    path = Path(exe).with_name("settings.json")
    if not path.exists():
        path = next((p for p in (HOME / "Documents" / d / "settings.json" for d in ("MesenCE", "Mesen2"))
                     if p.exists()), None)
    if not path:
        raise ValueError("open Mesen once first")
    data = json.loads(path.read_text(encoding="utf-8-sig"))

    def code(key):  # Mesen counts keys the way Avalonia does
        return {"Enter": 6, "Backspace": 2}.get(key) or 44 + ord(key) - ord("A")

    backup(path)
    for system in ("Nes", "Snes", "Sms", "PcEngine"):
        mapping = data.get(system, {}).get("Port1", {}).get("Mapping2")
        if mapping is None:
            continue
        for name, value in mapping.items():
            if isinstance(value, int):
                mapping[name] = code(PAD_KEYS[name]) if name in PAD_KEYS else 0
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def azahar_keys(exe):  # 3DS
    path = Path(exe).parent / "user" / "config" / "qt-config.ini"
    if not path.exists():
        path = APPDATA / "Azahar" / "config" / "qt-config.ini"
    if not path.exists():
        raise ValueError("open Azahar once first")
    found = re.search(r"(?m)^profile\s*=\s*(\d+)", path.read_text(encoding="utf-8-sig"))
    prefix = f"profiles\\{int(found[1]) + 1 if found else 1}\\"
    names = {"A": "button_a", "B": "button_b", "X": "button_x", "Y": "button_y", "L": "button_l",
             "R": "button_r", "Start": "button_start", "Select": "button_select"}
    values = {name: f'"code:{qt_code(HANDHELD_KEYS[button])},engine:keyboard"' for button, name in names.items()}
    # WASD is the circle pad; "$0" and "$1" are how the file writes ":" and "," inside another setting
    ways = ",".join(f"{way.lower()}:code$0{qt_code(HANDHELD_KEYS[way])}$1engine$0keyboard"
                    for way in ("Up", "Down", "Left", "Right"))
    values["circle_pad"] = f'"engine:analog_from_button,{ways}"'
    for name, value in list(values.items()):
        values[f"{name}\\default"] = "false"
    set_ini(path, "Controls", {prefix + name: value for name, value in values.items()})
    turbo = "Shortcuts\\Main%20Window\\Toggle%20Turbo%20Mode\\KeySeq"
    set_ini(path, "UI", {turbo: "Tab", turbo + "\\default": "false"})


# ares numbers the keys in the order Windows' raw input lists them
ARES_KEYS = {"1": 16, "2": 17, "3": 18, "4": 19, "Backspace": 28, "A": 35, "D": 38, "E": 39, "F": 40,
             "G": 41, "H": 42, "I": 43, "J": 44, "K": 45, "L": 46, "Q": 51, "S": 53, "T": 54, "W": 57,
             "Up": 86, "Down": 87, "Left": 88, "Right": 89, "Enter": 91}
# The consoles ares plays here have no stick, so WASD is the D-pad. Genesis A B C are the pad's west,
# south and east, so they land on J K L.
ARES_PAD = {"Pad.Up": "W", "Pad.Down": "S", "Pad.Left": "A", "Pad.Right": "D",
            "L-Up": "Up", "L-Down": "Down", "L-Left": "Left", "L-Right": "Right",
            "R-Up": "T", "R-Down": "G", "R-Left": "F", "R-Right": "H",
            "A..South": "K", "B..East": "L", "X..West": "J", "Y..North": "I",
            "L-Bumper": "Q", "R-Bumper": "E", "L-Trigger": "1", "R-Trigger": "3",
            "L-Stick..Click": "2", "R-Stick..Click": "4", "Select": "Backspace", "Start": "Enter"}


def ares_keys(exe):
    path = Path(exe).with_name("settings.bml")
    if not path.exists():
        path = LOCAL / "ares" / "settings.bml"
    if not path.exists():
        raise ValueError("open ares once first")
    lines, inside = path.read_text(encoding="utf-8-sig").splitlines(), False
    for i, line in enumerate(lines):
        if not line.startswith(" "):
            inside = line.strip() == "VirtualPad1"
        elif inside:
            name, _, value = line.strip().partition(":")
            if name in ARES_PAD:
                slots = (value.strip().split(";") + ["", "", ""])[:3]
                slots[1] = f"0x1/0/{ARES_KEYS[ARES_PAD[name]]}"  # the pad keeps the first slot
                lines[i] = f"  {name}: {';'.join(slots)}"
    backup(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


KEYBOARD_DEVICE = "DInput/0/Keyboard Mouse"
GC_KEYS = {"Buttons/A": "K", "Buttons/B": "J", "Buttons/X": "L", "Buttons/Y": "I", "Buttons/Z": "SPACE",
           "Buttons/Start": "RETURN", "Triggers/L": "Q", "Triggers/R": "E", "Triggers/L-Analog": "Q",
           "Triggers/R-Analog": "E", "D-Pad/Up": "UP", "D-Pad/Down": "DOWN", "D-Pad/Left": "LEFT",
           "D-Pad/Right": "RIGHT", "Main Stick/Up": "W", "Main Stick/Down": "S", "Main Stick/Left": "A",
           "Main Stick/Right": "D", "C-Stick/Up": "T", "C-Stick/Down": "G", "C-Stick/Left": "F",
           "C-Stick/Right": "H"}


def with_key(value, key):
    """A Dolphin control that answers to the pad's `value` and to a keyboard key."""
    pad = (value or "").split(f" | `{KEYBOARD_DEVICE}:")[0].strip()
    mine = f"`{KEYBOARD_DEVICE}:{key}`"
    return f"{pad} | {mine}" if pad else mine


def dolphin_folder(exe):
    return Path(exe).with_name("User") / "Config" if Path(exe).with_name("portable.txt").exists() \
        else APPDATA / "Dolphin Emulator" / "Config"


def dolphin_keys(exe):
    path = dolphin_folder(exe) / "GCPadNew.ini"
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    section = re.search(r"^\[GCPad1\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    now = {key.strip(): value.strip() for key, _, value in
           (line.partition("=") for line in (section[1] if section else "").splitlines())}
    values = {control: with_key(now.get(control), key) for control, key in GC_KEYS.items()}
    if "Device" not in now:
        values["Device"] = KEYBOARD_DEVICE
    set_ini(path, "GCPad1", values)
    set_ini(dolphin_folder(exe) / "Dolphin.ini", "Core", {"SIDevice0": 6})


# Project64 takes one thing per button, so N64 is on the keyboard only while no controller is plugged in
N64_KEYS = {"AnalogUp": 0x11, "AnalogDown": 0x1F, "AnalogLeft": 0x1E, "AnalogRight": 0x20,
            "CButtonUp": 0x14, "CButtonDown": 0x22, "CButtonLeft": 0x21, "CButtonRight": 0x23,
            "DPadUp": 0xC8, "DPadDown": 0xD0, "DPadLeft": 0xCB, "DPadRight": 0xCD,
            "ButtonA": 0x25, "ButtonB": 0x24, "ButtonZ": 0x39, "ButtonL": 0x10, "ButtonR": 0x12,
            "ButtonStart": 0x1C}
SYSTEM_KEYBOARD = "{6F1D2B61-D5A0-11CF-BFC7-444553540000}"
N64_BLOCK = re.compile(r"^\[Input-Controller 1\]\r?\n(?:(?!\[).*\r?\n?)*", re.M)


def xinput_connected():
    state = (C.c_ubyte * 16)()
    try:
        return any(C.windll.xinput1_4.XInputGetState(i, state) == 0 for i in range(4))
    except (AttributeError, OSError):
        return True  # can't tell, so leave the controller's settings alone


def project64_keys(exe, pad_plugged_in):
    path = Path(exe).with_name("Config") / "Project64.cfg"
    saved = path.with_name("Project64.cfg.arcade-pad")  # the controller's set, while the keyboard is in
    text = path.read_bytes().decode("latin-1") if path.exists() else ""
    found = N64_BLOCK.search(text)
    block = found[0].strip() if found else ""
    if pad_plugged_in:
        if SYSTEM_KEYBOARD not in block or not saved.exists():
            return
        new = saved.read_bytes().decode("latin-1").strip()
    else:
        if SYSTEM_KEYBOARD in block:
            return
        if block:
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(block.encode("latin-1"))
        new = "[Input-Controller 1]\n" + "\n".join(
            f"{name}={SYSTEM_KEYBOARD} {code:02X} 0 5" for name, code in sorted(N64_KEYS.items()))
    backup(path)
    text = N64_BLOCK.sub(lambda _: new + "\n\n", text) if found else text + "\n" + new + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("latin-1"))


KEY_WRITERS = {"mgba": mgba_keys, "melonds": melonds_keys, "mesen": mesen_keys, "ares": ares_keys,
               "dolphin": dolphin_keys, "azahar": azahar_keys}  # PCSX2 and DuckStation start with this layout already
KEYS_DONE = Path(__file__).with_name("keys.done.json")
# raise a number when an emulator's layout changes, so that it is written again
KEY_LAYOUT = {"mgba": 3, "melonds": 3}


def keyboard(exe):
    """Give an emulator the keyboard layout, just before it starts. Written once, so that keys changed
    afterwards stay changed. A problem here must never stop a game from starting."""
    name = kind(exe)
    try:
        if Path(exe).name.lower() in running():
            return
        if name == "project64":
            return project64_keys(exe, xinput_connected())
        done = json.loads(KEYS_DONE.read_text(encoding="utf-8")) if KEYS_DONE.exists() else []
        mark = f"{exe}|{KEY_LAYOUT[name]}" if name in KEY_LAYOUT else str(exe)
        if name in KEY_WRITERS and mark not in done:
            KEY_WRITERS[name](exe)
            KEYS_DONE.write_text(json.dumps([*done, mark], indent=1), encoding="utf-8")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"keyboard keys for {name}: {error}", file=sys.stderr)


WRITERS = {"mgba": mgba, "melonds": melonds, "mesen": mesen, "pcsx2-qt": pcsx2, "dolphin": dolphin,
           "project64": project64, "ares": ares}


def kind(exe):
    stem = Path(exe).stem.lower()
    return "duckstation" if stem.startswith("duckstation") else stem


def running():
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         creationflags=NO_WINDOW).stdout
    return {line.split('","')[0].strip('"').lower() for line in out.splitlines()}


def apply(emulators, pad, letters):
    """Write `pad` into each installed emulator. Returns {kind: None if done, else why not}."""
    open_now, done = running(), {}
    mapping = parse(pad["mapping"])
    for exe in emulators.values():
        name = kind(exe)
        writer = duckstation if name == "duckstation" else WRITERS.get(name)
        if name in done or not writer:
            continue
        try:
            if Path(exe).name.lower() in open_now:
                raise ValueError("close it first")  # it would overwrite the change on exit
            writer(exe, pad, mapping, letters)
            done[name] = None
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            done[name] = str(error)
    return done


if __name__ == "__main__":
    if sys.argv[1:2] == ["--list"]:
        print(json.dumps(list_sdl(sys.argv[2])))
    elif sys.argv[1:2] == ["--dinput"]:
        print(json.dumps(list_dinput()))
