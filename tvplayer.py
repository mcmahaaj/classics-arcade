"""Show a running emulator inside the TV cabinet.

Usage: tvplayer.py PID EMULATOR_PATH

A full screen window draws the TV. The emulator's own window is moved into the screen opening and
clipped, so its title bar and menus don't show. The emulator itself is not changed.
"""
import ctypes
import json
import re
import sys
from ctypes import wintypes as W
from pathlib import Path

# Emulators this has been set up for: (menu bar, status bar) drawn inside their window, at 100% scaling.
TRIM = {"mgba": (22, 0), "project64": (0, 22)}

# The look is kept in one file, so the arcade page and the in-game TV always agree.
LOOK_FILE = Path(__file__).parent / "tvlook.json"
DEFAULT_LOOK = {"style": "brown", "cabinet": "#2f6f8f", "trim": "#e8c15a", "name": "CLASSICS ARCADE",
                "speaker": True, "games": True}
STYLE_NAMES = {"brown": "Classic brown", "grape": "Handheld purple", "clear": "See-through", "custom": "My colors"}
# cabinet, four rings from the screen outwards, lettering, speaker slots (0xRRGGBB)
STYLES = {
    "brown": (0x3D2A1B, 0x0B0806, 0x8A7357, 0x1A120C, 0x5A422C, 0xE6CFA4, 0x120C08),
    "grape": (0x5B3F99, 0x1B1230, 0xA890DC, 0x2C1D52, 0x7357B4, 0xEFE8FF, 0x241646),
    "clear": (0x6F9A85, 0x10151C, 0xF0F6FF, 0x8FA8A8, 0xB9D3CC, 0xFFFFFF, 0x1E3A2E),
}


def clean_look(data):
    """Only known settings with sensible values; anything else falls back to the default."""
    look = dict(DEFAULT_LOOK)
    if not isinstance(data, dict):
        return look
    if data.get("style") in STYLE_NAMES:
        look["style"] = data["style"]
    for key in ("cabinet", "trim"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(data.get(key))):
            look[key] = data[key].lower()
    if isinstance(data.get("name"), str):
        look["name"] = data["name"][:24]
    for key in ("speaker", "games"):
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


def mix(color, other, amount):
    return sum(int((color >> n & 255) * (1 - amount) + (other >> n & 255) * amount) << n for n in (0, 8, 16))


def palette(look):
    if look["style"] != "custom":
        return STYLES[look["style"]]
    case, trim = int(look["cabinet"][1:], 16), int(look["trim"][1:], 16)
    bright = (299 * (case >> 16) + 587 * (case >> 8 & 255) + 114 * (case & 255)) // 1000 > 150
    return (case, mix(case, 0, .75), trim, mix(case, 0, .55), mix(case, 0xFFFFFF, .18),
            0x1A1A1A if bright else 0xFFFFFF, mix(case, 0, .65))


GWL_STYLE, GWLP_HWNDPARENT = -16, -8
WS_FRAME_BITS = 0x00C00000 | 0x00040000  # caption, sizing border
WM_DESTROY, WM_PAINT, WM_CLOSE, WM_TIMER, WM_LBUTTONUP = 0x0002, 0x000F, 0x0010, 0x0113, 0x0202

user, gdi, kernel = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
comdlg = ctypes.windll.comdlg32
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
ENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", W.UINT), ("proc", WNDPROC), ("cls_extra", ctypes.c_int), ("wnd_extra", ctypes.c_int),
                ("instance", W.HINSTANCE), ("icon", W.HICON), ("cursor", W.HANDLE), ("background", W.HBRUSH),
                ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]


class CHOOSECOLOR(ctypes.Structure):
    _fields_ = [("size", W.DWORD), ("owner", W.HWND), ("instance", W.HWND), ("result", W.DWORD),
                ("custom", ctypes.POINTER(W.DWORD)), ("flags", W.DWORD), ("data", W.LPARAM),
                ("hook", ctypes.c_void_p), ("template", W.LPCWSTR)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", W.HDC), ("erase", W.BOOL), ("rect", W.RECT), ("restore", W.BOOL), ("update", W.BOOL),
                ("reserved", ctypes.c_byte * 32)]


def declare(function, result, *args):
    function.restype, function.argtypes = result, list(args)


H = ctypes.c_void_p
declare(user.SetLayeredWindowAttributes, W.BOOL, W.HWND, W.DWORD, W.BYTE, W.DWORD)
declare(user.SetFocus, W.HWND, W.HWND)
declare(user.DestroyWindow, W.BOOL, W.HWND)
declare(user.InvalidateRect, W.BOOL, W.HWND, H, W.BOOL)
declare(user.DefWindowProcW, LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
declare(user.CreateWindowExW, W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, H)
declare(user.SetWindowLongPtrW, LRESULT, W.HWND, ctypes.c_int, LRESULT)
declare(user.GetWindowLongPtrW, LRESULT, W.HWND, ctypes.c_int)
declare(user.SetWindowPos, W.BOOL, W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT)
declare(user.SetWindowRgn, ctypes.c_int, W.HWND, H, W.BOOL)
declare(user.LoadCursorW, W.HANDLE, W.HINSTANCE, H)
declare(user.BeginPaint, H, W.HWND, H)
declare(user.FillRect, ctypes.c_int, H, H, H)
declare(user.DrawTextW, ctypes.c_int, H, W.LPCWSTR, ctypes.c_int, H, W.UINT)
declare(gdi.CreateSolidBrush, H, W.DWORD)
declare(gdi.CreatePen, H, ctypes.c_int, ctypes.c_int, W.DWORD)
declare(gdi.CreateRoundRectRgn, H, *[ctypes.c_int] * 6)
declare(gdi.CreateFontW, H, *[ctypes.c_int] * 5, *[W.DWORD] * 8, W.LPCWSTR)
declare(gdi.SelectObject, H, H, H)
declare(gdi.DeleteObject, W.BOOL, H)
declare(gdi.RoundRect, W.BOOL, H, *[ctypes.c_int] * 6)
declare(gdi.Ellipse, W.BOOL, H, *[ctypes.c_int] * 4)
declare(gdi.SetTextColor, W.DWORD, H, W.DWORD)
declare(gdi.SetBkMode, ctypes.c_int, H, ctypes.c_int)
declare(kernel.OpenProcess, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
declare(kernel.WaitForSingleObject, W.DWORD, W.HANDLE, W.DWORD)


def rgb(value):
    """0xRRGGBB to the order Windows wants."""
    return (value & 0xFF) << 16 | value & 0xFF00 | value >> 16


def layout(width, height, scale=1):
    """The same 4:3 screen the arcade page uses: (left, top, right, bottom) in real pixels."""
    short = min(width, height) / scale
    edge = max(30, min(72, short * .06)) * scale
    panel = max(74, min(120, short * .12)) * scale
    w = int(min(width - 2 * edge, (height - edge - panel) * 4 / 3))
    h = w * 3 // 4
    left, top = (width - w) // 2, int((height - panel - h) // 2 + 4 * scale)
    return left, top, left + w, top + h


def screen_scale():
    return (user.GetDpiForSystem() or 96) / 96


# Project64's graphics plugin draws at a fixed size however big its window is, so for a game in the
# TV that size is changed to fit the screen, and the old values are put back afterwards.
def gliden_ini(exe):
    return Path(exe).parent / "Plugin" / "GFX" / "GLideN64" / "GLideN64.ini"


def set_size(ini, width, height):
    data = ini.read_bytes()
    for key, value in ((b"Width", width), (b"Height", height)):
        data = re.sub(rb"(?m)^(video\\windowed" + key + rb"=)\d+", lambda m: m[1] + str(value).encode(), data)
    ini.write_bytes(data)


def restore(exe):
    ini = gliden_ini(exe)
    backup = ini.with_suffix(".before-tv")
    if backup.exists():
        set_size(ini, *backup.read_text().split())
        backup.unlink()


def prepare(exe):
    """Call before starting an emulator in the TV."""
    ini = gliden_ini(exe)
    if Path(exe).stem.lower() != "project64" or not ini.exists():
        return
    restore(exe)  # in case the last game didn't end cleanly
    found = dict(re.findall(rb"(?m)^video\\windowed(Width|Height)=(\d+)", ini.read_bytes()))
    if len(found) != 2:
        return
    ini.with_suffix(".before-tv").write_text(f"{int(found[b'Width'])} {int(found[b'Height'])}")
    user.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    old = user.SetThreadDpiAwarenessContext(-4)  # real pixels
    left, top, right, bottom = layout(user.GetSystemMetrics(0), user.GetSystemMetrics(1), screen_scale())
    user.SetThreadDpiAwarenessContext(old)
    set_size(ini, right - left, bottom - top)


def main_window(pid):
    """The emulator's biggest visible window."""
    found = []

    def each(hwnd, _):
        owner, rect = W.DWORD(), W.RECT()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            user.GetWindowRect(hwnd, ctypes.byref(rect))
            area = (rect.right - rect.left) * (rect.bottom - rect.top)
            if area > 100 * 100:
                found.append((area, hwnd))
        return True

    user.EnumWindows(ENUMPROC(each), 0)
    return max(found)[1] if found else None


class TV:
    def __init__(self, process, game, emulator):
        self.process, self.game, self.trim = process, game, TRIM[emulator]
        self.look = load_look()
        self.width, self.height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
        self.scale = screen_scale()
        self.screen = layout(self.width, self.height, self.scale)
        px = self.px
        middle = self.screen[3] + (self.height - self.screen[3]) // 2 + px(12)
        right = self.screen[2] - px(30)
        self.led = (right - px(8), middle - px(4), right, middle + px(4))
        self.decor = (right - px(43), middle)
        self.knob = (right - px(97), middle)
        self.eject = (right - px(280), middle - px(18), right - px(140), middle + px(18))
        self.middle = middle
        self.proc = WNDPROC(self.message)  # kept so it isn't garbage collected
        self.panel = self.shade = None
        cls = WNDCLASS(proc=self.proc, name="ClassicsArcadeTV", cursor=user.LoadCursorW(None, 32512))
        user.RegisterClassW(ctypes.byref(cls))
        # tool window (no taskbar entry) that never takes the keyboard away from the game
        self.hwnd = user.CreateWindowExW(0x00000080 | 0x08000000, "ClassicsArcadeTV", "Classics Arcade TV",
                                         0x80000000, 0, 0, self.width, self.height, None, None, None, None)

    def px(self, value):
        return round(value * self.scale)

    def show(self):
        user.ShowWindow(self.game, 1)  # a maximised window can't be moved
        style = self.original = user.GetWindowLongPtrW(self.game, GWL_STYLE)
        user.SetWindowLongPtrW(self.game, GWL_STYLE, style & ~WS_FRAME_BITS)
        user.SetWindowLongPtrW(self.game, GWLP_HWNDPARENT, self.hwnd)  # keeps the game above the TV
        user.ShowWindow(self.hwnd, 4)  # show without activating
        user.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        self.fit()
        user.SetForegroundWindow(self.game)
        user.SetTimer(self.hwnd, 1, 500, None)

    def fit(self):
        """Put the game's picture exactly over the screen opening and cut off everything around it."""
        window, client, origin = W.RECT(), W.RECT(), W.POINT()
        user.GetWindowRect(self.game, ctypes.byref(window))
        user.GetClientRect(self.game, ctypes.byref(client))
        user.ClientToScreen(self.game, ctypes.byref(origin))
        scale = (user.GetDpiForWindow(self.game) or 96) / 96
        menu, status = (round(v * scale) for v in self.trim)
        left, top, right, bottom = self.screen
        w, h = right - left, bottom - top
        before_x, before_y = origin.x - window.left, origin.y - window.top + menu
        after_x = window.right - window.left - before_x - client.right
        after_y = window.bottom - window.top - (origin.y - window.top) - client.bottom + status
        want = (left - before_x, top - before_y, w + before_x + after_x, h + before_y + after_y)
        have = (window.left, window.top, window.right - window.left, window.bottom - window.top)
        if want != have:
            user.SetWindowPos(self.game, None, *want, 0x0004 | 0x0010 | 0x0020)
            region = gdi.CreateRoundRectRgn(before_x, before_y, before_x + w + 1, before_y + h + 1, 60, 50)
            user.SetWindowRgn(self.game, region, True)  # Windows owns the region from here

    def box(self, dc, rect, color, radius):
        brush, pen = gdi.CreateSolidBrush(rgb(color)), gdi.CreatePen(0, 1, rgb(color))
        old_brush, old_pen = gdi.SelectObject(dc, brush), gdi.SelectObject(dc, pen)
        gdi.RoundRect(dc, *rect, radius, radius)
        gdi.SelectObject(dc, old_brush)
        gdi.SelectObject(dc, old_pen)
        gdi.DeleteObject(brush)
        gdi.DeleteObject(pen)

    def text(self, dc, words, rect, size, color, face, flags, weight=700):
        font = gdi.CreateFontW(-size, 0, 0, 0, weight, int(face == "Georgia"), 0, 0, 1, 0, 0, 5, 0, face)
        old = gdi.SelectObject(dc, font)
        gdi.SetBkMode(dc, 1)
        gdi.SetTextColor(dc, rgb(color))
        user.DrawTextW(dc, words, -1, ctypes.byref(W.RECT(*rect)), flags | 0x0004 | 0x0020 | 0x0800)  # centred vertically, "&" shown as typed
        gdi.SelectObject(dc, old)
        gdi.DeleteObject(font)

    def disc(self, dc, x, y, radius, color):
        brush, pen = gdi.CreateSolidBrush(rgb(color)), gdi.CreatePen(0, 1, rgb(color))
        old_brush, old_pen = gdi.SelectObject(dc, brush), gdi.SelectObject(dc, pen)
        gdi.Ellipse(dc, x - radius, y - radius, x + radius + 1, y + radius + 1)
        gdi.SelectObject(dc, old_brush)
        gdi.SelectObject(dc, old_pen)
        gdi.DeleteObject(brush)
        gdi.DeleteObject(pen)

    def draw_knob(self, dc, centre, pointer):
        x, y = centre
        px = self.px
        self.disc(dc, x, y + px(2), px(17), 0x000000)
        for radius, shift, color in ((17, 0, 0x222222), (15, 1, 0x4A4846), (13, 2, 0x6D6A66),
                                     (10, 3, 0x8F8C88), (7, 4, 0xBAB7B3), (3, 5, 0xEEEEEE)):
            self.disc(dc, x - px(shift), y - px(shift), px(radius), color)
        if pointer:
            self.box(dc, (x - px(2), y - px(14), x + px(2), y - px(2)), 0x222222, px(3))

    def paint(self, dc):
        case, ring1, ring2, ring3, ring4, ink, slot = palette(self.look)
        left, top, right, bottom = self.screen
        px = self.px
        side = left // 2  # the cabinet's sides are half the leftover width; the rest is the dark room
        self.box(dc, (0, 0, self.width + 1, self.height + 1), 0x0B0A0D, 0)
        self.box(dc, (side, 0, self.width - side, self.height + 1), case, 0)
        if self.look["style"] == "clear":  # the circuit board showing through, and its screws
            for x in range(side + px(12), self.width - side, px(31)):
                self.box(dc, (x, 0, x + px(2), self.height), mix(case, 0xB0FFC8, .35), 0)
            for y in range(px(30), self.height, px(41)):
                self.box(dc, (side, y, self.width - side, y + px(2)), mix(case, 0xB0FFC8, .25), 0)
            for x in (side + px(24), self.width - side - px(24)):
                for y in (px(22), self.height - px(22)):
                    self.disc(dc, x, y, px(8), 0xC8C8CE)
                    self.box(dc, (x - px(6), y - px(1), x + px(6), y + px(1)), 0x333333, 0)
        self.box(dc, (side, 0, side + px(3), self.height), ring2, 0)
        self.box(dc, (self.width - side - px(3), 0, self.width - side, self.height), ring2, 0)
        for grow, color in ((26, ring4), (19, ring3), (15, ring2), (8, ring1)):
            g = px(grow)
            self.box(dc, (left - g, top - g, right + g, bottom + g), color, px(90) + g * 2)
        self.box(dc, (left, top, right, bottom), 0x000000, 60)
        middle = self.middle
        name_right = left + px(30)
        if self.look["name"]:
            name_right = left + px(30) + px(12) * len(self.look["name"]) + px(20)
            self.text(dc, self.look["name"], (left + px(30), middle - px(20), name_right, middle + px(20)),
                      px(14), ink, "Georgia", 0)
        if self.look["speaker"]:
            for x in range(name_right, self.eject[0] - px(20), px(8)):
                self.box(dc, (x, middle - px(18), x + px(3), middle + px(18)), slot, 0)
        self.box(dc, self.eject, slot, px(14))
        self.text(dc, "\u23cf  EJECT GAME", self.eject, px(12), 0xFFFFFF, "Segoe UI Symbol", 0x0001)
        self.draw_knob(dc, self.knob, True)
        x, y = self.knob
        self.text(dc, "SETTINGS", (x - px(40), y + px(19), x + px(40), y + px(33)), px(10), ink, "Courier New", 0x0001)
        self.draw_knob(dc, self.decor, False)
        self.disc(dc, self.led[0] + px(4), middle, px(6), mix(0xFF4B3A, case, .6))
        self.disc(dc, self.led[0] + px(4), middle, px(4), 0xFF4B3A)

    def pick_color(self, current):
        """The standard Windows color picker; returns "#rrggbb" or None."""
        value = int(current[1:], 16)
        custom = (W.DWORD * 16)(*[0xFFFFFF] * 16)
        choose = CHOOSECOLOR(size=ctypes.sizeof(CHOOSECOLOR), owner=self.hwnd, result=rgb(value),
                             custom=custom, flags=0x0001 | 0x0002)
        if not comdlg.ChooseColorW(ctypes.byref(choose)):
            return None
        return "#%06x" % rgb(choose.result)

    # ---- the settings panel, drawn to match "Visual settings" on the arcade page
    PANEL_W, PANEL_H = 380, 626

    def open_settings(self):
        self.look, self.editing = load_look(), False
        self.zoom = min(self.scale, self.height * .94 / self.PANEL_H)
        w, h = round(self.PANEL_W * self.zoom), round(self.PANEL_H * self.zoom)
        topmost, tool, layered = 0x00000008, 0x00000080, 0x00080000
        # a dimmed backdrop, like the page's; clicking it closes the panel
        self.shade = user.CreateWindowExW(topmost | tool | layered, "ClassicsArcadeTV", None, 0x80000000,
                                          0, 0, self.width, self.height, self.hwnd, None, None, None)
        user.SetLayeredWindowAttributes(self.shade, 0, 170, 2)
        user.ShowWindow(self.shade, 4)
        self.panel = user.CreateWindowExW(topmost | tool, "ClassicsArcadeTV", "Visual settings", 0x80000000,
                                          (self.width - w) // 2, (self.height - h) // 2, w, h,
                                          self.shade, None, None, None)
        user.SetWindowRgn(self.panel, gdi.CreateRoundRectRgn(0, 0, w + 1, h + 1, self.z(28), self.z(28)), True)
        user.ShowWindow(self.panel, 5)
        user.SetForegroundWindow(self.panel)

    def close_settings(self):
        shade, self.shade, self.panel = self.shade, None, None
        user.DestroyWindow(shade)  # takes the panel it owns with it
        user.SetForegroundWindow(self.game)

    def z(self, value):
        return round(value * self.zoom)

    def rows(self):
        """(kind, key, label, top, height) in page pixels; used both to draw and to click."""
        y, rows = 62, []
        def add(kind, key, label, height=38):
            nonlocal y
            rows.append((kind, key, label, y, height))
            y += height
        add("legend", None, "TV style", 24)
        for key, label in STYLE_NAMES.items():
            add("style", key, label)
        add("legend", None, "Make it yours", 30)
        add("color", "cabinet", "Cabinet color")
        add("color", "trim", "Trim color")
        add("name", "name", "Name on the TV")
        add("check", "speaker", "Speaker grille")
        add("legend", None, "When a game opens", 30)
        add("frame", True, "Inside the TV (default)")
        add("frame", False, "No TV border")
        return rows

    def paint_panel(self, dc):
        z, look, width = self.z, self.look, self.PANEL_W
        def area(left, top, right, bottom):
            return (z(left), z(top), z(right), z(bottom))
        def words(text, left, top, right, height, size=15, color=0xF2F2F4, flags=0, weight=400):
            self.text(dc, text, area(left, top, right, top + height), z(size), color, "Segoe UI", flags, weight)
        def framed(left, top, right, bottom, fill, edge, radius, line=2):
            self.box(dc, area(left, top, right, bottom), edge, z(radius))
            self.box(dc, (z(left) + z(line), z(top) + z(line), z(right) - z(line), z(bottom) - z(line)), fill, z(radius))
        card = 0x17181D
        self.box(dc, area(0, 0, width + 2, self.PANEL_H + 2), 0x555A66, 0)
        self.box(dc, (z(2), z(2), z(width) - z(2), z(self.PANEL_H) - z(2)), card, z(26))
        words("Visual settings", 24, 20, width, 30, 20, weight=700)
        for kind, key, label, y, height in self.rows():
            mid = y + height // 2
            if kind == "legend":
                words(label, 24, y, width, height, 13, 0xA9ABB3)
                continue
            words(label, 24, y, 220, height)
            if kind == "style":
                colors = palette(dict(look, style=key))
                framed(width - 122, mid - 12, width - 78, mid + 12, colors[0], mix(colors[0], 0xFFFFFF, .3), 10)
                if key == "custom":
                    self.box(dc, area(width - 92, mid - 10, width - 80, mid + 10), colors[2], 0)
            if kind in ("style", "frame"):
                on = look["style"] == key if kind == "style" else look["games"] == key
                x, cy = z(width - 34), z(mid)
                self.disc(dc, x, cy, z(10), 0xE8A33D if on else 0xFFFFFF)
                if on:
                    self.disc(dc, x, cy, z(7), card)
                    self.disc(dc, x, cy, z(5), 0xE8A33D)
            elif kind == "color":
                framed(width - 68, mid - 14, width - 24, mid + 14, int(look[key][1:], 16), 0x6B6E78, 4, 1)
            elif kind == "name":
                framed(width - 214, mid - 15, width - 24, mid + 15, 0x0D0E11, 0xFFFFFF if self.editing else 0x454954, 12, 1)
                words(look["name"] + ("|" if self.editing else ""), width - 204, mid - 15, width - 30, 30, 14, 0xFFFFFF)
            elif kind == "check":
                framed(width - 44, mid - 10, width - 24, mid + 10, 0xE8A33D if look[key] else 0xFFFFFF,
                       0xE8A33D if look[key] else 0x999999, 5, 1)
                if look[key]:
                    words("\u2713", width - 44, mid - 11, width - 24, 20, 15, 0x17181D, 0x0001, 700)
        framed(width - 112, self.PANEL_H - 58, width - 24, self.PANEL_H - 20, 0xFFFFFF, 0xFFFFFF, 12)
        words("Done", width - 112, self.PANEL_H - 58, width - 24, 38, 15, 0x000000, 0x0001, 600)

    def change(self, **values):
        self.look = save_look(dict(self.look, **values))
        user.InvalidateRect(self.hwnd, None, False)
        user.InvalidateRect(self.panel, None, False)

    def panel_click(self, x, y):
        x, y = x / self.zoom, y / self.zoom
        self.editing = False
        if y >= self.PANEL_H - 58 and x >= self.PANEL_W - 112:
            return self.close_settings()
        for kind, key, label, top, height in self.rows():
            if not top <= y < top + height:
                continue
            if kind == "style":
                self.change(style=key)
            elif kind == "color":
                color = self.pick_color(self.look[key])
                if color:
                    self.change(**{key: color, "style": "custom"})
            elif kind == "name":
                self.editing = True
                user.SetFocus(self.panel)
            elif kind == "check":
                self.change(**{key: not self.look[key]})
            elif kind == "frame" and not key:
                self.change(games=False)
                self.close_settings()
                return self.release()
            elif kind == "frame":
                self.change(games=True)
        user.InvalidateRect(self.panel, None, False)

    def panel_key(self, code):
        if code == 27 or (code == 13 and not self.editing):
            return self.close_settings()
        if not self.editing:
            return
        if code == 13:
            self.editing = False
        elif code == 8:
            return self.change(name=self.look["name"][:-1])
        elif code >= 32:
            return self.change(name=self.look["name"] + chr(code))
        user.InvalidateRect(self.panel, None, False)

    def release(self):
        """Hand the game back its own window and take the TV away."""
        user.KillTimer(self.hwnd, 1)
        user.SetWindowLongPtrW(self.game, GWLP_HWNDPARENT, 0)  # or closing the TV would close the game too
        user.SetWindowRgn(self.game, None, True)
        user.SetWindowLongPtrW(self.game, GWL_STYLE, self.original)
        user.SetWindowPos(self.game, None, self.screen[0], self.screen[1], 0, 0, 0x0001 | 0x0004 | 0x0020)
        user.SetForegroundWindow(self.game)
        user.DestroyWindow(self.hwnd)

    def message(self, hwnd, msg, wparam, lparam):
        if hwnd and hwnd in (self.panel, self.shade):
            if msg == WM_PAINT:
                ps = PAINTSTRUCT()
                dc = user.BeginPaint(hwnd, ctypes.byref(ps))
                if hwnd == self.panel:
                    self.paint_panel(dc)
                else:
                    self.box(dc, (0, 0, self.width + 1, self.height + 1), 0x000000, 0)
                user.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == WM_LBUTTONUP:
                if hwnd == self.panel:
                    self.panel_click(lparam & 0xFFFF, lparam >> 16 & 0xFFFF)
                else:
                    self.close_settings()
                return 0
            if msg == 0x0102 and hwnd == self.panel:  # a typed character, including Esc and Enter
                self.panel_key(wparam)
                return 0
            return user.DefWindowProcW(hwnd, msg, wparam, lparam)
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            self.paint(user.BeginPaint(hwnd, ctypes.byref(ps)))
            user.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_TIMER:
            if kernel.WaitForSingleObject(self.process, 0) == 0 or not user.IsWindow(self.game):
                user.DestroyWindow(hwnd)  # the game was closed
            else:
                self.fit()
            return 0
        if msg == WM_LBUTTONUP:
            x, y = lparam & 0xFFFF, lparam >> 16 & 0xFFFF
            if self.eject[0] <= x <= self.eject[2] and self.eject[1] <= y <= self.eject[3]:
                user.PostMessageW(self.game, WM_CLOSE, 0, 0)  # lets the emulator save as usual
            elif abs(x - self.knob[0]) <= self.px(24) and abs(y - self.knob[1]) <= self.px(28):
                self.open_settings()
            return 0
        if msg == WM_DESTROY and hwnd == self.hwnd:
            user.PostQuitMessage(0)
            return 0
        return user.DefWindowProcW(hwnd, msg, wparam, lparam)


def run(pid, emulator):
    user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # real pixels on scaled displays
    process = kernel.OpenProcess(0x00100000, False, pid)  # just enough to notice when it exits
    if not process:
        return
    game = None
    for _ in range(150):  # up to 15 seconds for the window to appear
        if kernel.WaitForSingleObject(process, 100) == 0:
            return
        game = main_window(pid)
        if game:
            break
    if not game:
        return
    kernel.WaitForSingleObject(process, 700)  # let the emulator finish arranging itself
    tv = TV(process, main_window(pid) or game, emulator)
    tv.show()
    message = W.MSG()
    while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user.TranslateMessage(ctypes.byref(message))
        user.DispatchMessageW(ctypes.byref(message))


if __name__ == "__main__":
    pid, exe = int(sys.argv[1]), sys.argv[2]
    run(pid, Path(exe).stem.lower())
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if handle:
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)  # the emulator may save its settings as it closes
    restore(exe)
