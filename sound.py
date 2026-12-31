"""How loud the games are: one overall level and one per console.

The level is set on the emulator's own slider in the Windows volume mixer, so it works the same for every
emulator without touching their settings, and leaves the rest of the PC alone.
"""
import contextlib
import ctypes
import json
import sys
import threading
import time
from pathlib import Path

FILE = Path(__file__).parent / "sound.json"


def clean(data):
    """Whole numbers from 0 to 100; anything else is dropped."""
    def level(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100

    data = data if isinstance(data, dict) else {}
    systems = data.get("systems") if isinstance(data.get("systems"), dict) else {}
    return {"volume": round(data["volume"]) if level(data.get("volume")) else 100,
            "systems": {str(k)[:20]: round(v) for k, v in list(systems.items())[:40] if level(v)}}


def load():
    try:
        return clean(json.loads(FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return clean({})


def save(data):
    sound = clean(data)
    FILE.write_text(json.dumps(sound, indent=1), encoding="utf-8")
    return sound


def level(system):
    """How loud this console should be, from 0 to 1."""
    sound = load()
    return sound["volume"] * sound["systems"].get(system, 100) / 10000


# ---- the Windows volume mixer -----------------------------------------------------------------------

def guid(text):
    value = (ctypes.c_byte * 16)()
    ctypes.oledll.ole32.CLSIDFromString(text, value)
    return value


def method(obj, index, *types):
    """One method of a COM object, found by its place in the object's table."""
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    call = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])

    def run(*args):
        result = call(obj, *args)
        if result < 0:
            raise OSError(f"Windows sound call failed ({result & 0xFFFFFFFF:#x})")

    return run


@contextlib.contextmanager
def held(owned):
    """Hand every COM object made inside the block back to Windows afterwards."""
    try:
        yield owned
    finally:
        for obj in reversed(owned):
            if obj:
                table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)  # Release


def sessions(pid, owned):
    """The volume sliders a program has in the mixer (none until it has made a sound)."""
    def new():
        owned.append(ctypes.c_void_p())
        return owned[-1]

    def query(obj, iid):
        found = new()
        method(obj, 0, ctypes.c_void_p, ctypes.c_void_p)(guid(iid), ctypes.byref(found))
        return found

    enumerator, device, manager, listing = new(), new(), new(), new()
    ctypes.oledll.ole32.CoCreateInstance(guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), None, 23,
                                         guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}"), ctypes.byref(enumerator))
    method(enumerator, 4, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)(0, 1, ctypes.byref(device))  # speakers
    method(device, 3, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p)(
        guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"), 23, None, ctypes.byref(manager))
    method(manager, 5, ctypes.c_void_p)(ctypes.byref(listing))
    count = ctypes.c_int()
    method(listing, 3, ctypes.c_void_p)(ctypes.byref(count))
    found = []
    for i in range(count.value):
        control = new()
        method(listing, 4, ctypes.c_int, ctypes.c_void_p)(i, ctypes.byref(control))
        details = query(control, "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
        owner = ctypes.c_ulong()
        try:
            method(details, 14, ctypes.c_void_p)(ctypes.byref(owner))
        except OSError:
            continue  # a sound shared by several programs
        if owner.value == pid:
            found.append(query(control, "{87CE5498-68D6-44E5-9215-6DA47EF883D8}"))
    return found


def set_volume(pid, value, before=None):
    """Set a program's sliders, unless neither the level nor their number has changed since `before`.
    Returns what to pass as `before` next time."""
    with held([]) as owned:
        sliders = sessions(pid, owned)
        now = (value, len(sliders))
        if now != before:
            for slider in sliders:
                method(slider, 3, ctypes.c_float, ctypes.c_void_p)(value, None)
        return now


def follow(process, system):
    """Keep a running game at the chosen level, including changes made while it plays."""
    def run():
        ctypes.windll.ole32.CoInitialize(None)
        before, started = None, time.monotonic()
        while process.poll() is None:
            try:
                before = set_volume(process.pid, level(system), before)
            except OSError:
                pass  # no speakers just now
            time.sleep(.1 if time.monotonic() - started < 15 else .5)  # quick while the boot sound starts

    if sys.platform == "win32":
        threading.Thread(target=run, daemon=True).start()
