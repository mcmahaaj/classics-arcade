"""Old-TV effects over a running game: a see-through sheet of glass laid over the emulator's picture.

It is a layered window that lets every click through, owned by the game's window so it stays on top of it.
Scanlines, phosphor stripes, curved-tube shading and glare can be painted this way; anything that would
change the picture itself (blur, glow) can't. Windows only.
"""
import ctypes
import functools
from ctypes import wintypes as W

PARTS = ("scan", "mask", "curve", "glare")


@functools.lru_cache(maxsize=4)
def paint(w, h, parts):
    """The sheet as premultiplied BGRA rows, top first."""
    step = 4  # shading changes slowly, so it is worked out once for every few pixels across
    columns = range(0, w, step)
    nx = [(x + step / 2) / w for x in columns]
    stripes = ((0, 0, 14), (0, 12, 0), (16, 4, 0))  # red, green and blue phosphors (B, G, R)
    lines = (0, 26, 92, 26)  # how dark each row of the gap between beam lines is, out of 255
    rows = []
    for y in range(h):
        ny = (y + .5) / h
        scan = lines[y % 4] / 255 if "scan" in parts else 0
        across = []
        for x in nx:
            black = scan
            if "curve" in parts:
                d = ((x - .5) / .5) ** 2 * .5 + ((ny - .5) / .5) ** 2 * .5  # 0 in the middle, 1 in a corner
                shade = min(.82, max(0.0, d - .34) ** 2 * 2.1)
                black = 1 - (1 - black) * (1 - shade)
            white = 0.0
            if "glare" in parts:
                white = .17 * max(0.0, 1 - ((x - .17) / .27) ** 2 - ((ny - .12) / .2) ** 2)
                band = x + ny * .55  # a diagonal sheen along the bulge of the glass
                white += .055 * max(0.0, 1 - abs(band - .98) / .07) + .035 * max(0.0, 1 - abs(band - 1.12) / .03)
                white += .08 * max(0.0, 1 - ((x - .74) / .4) ** 2 - ((ny - 1) / .11) ** 2)
            across.append((round(black * 255), round(white * 255)))
        row, cache = bytearray(), {}
        for i, key in enumerate(across):
            phase = (i * step) % 3
            run = cache.get((key, phase))
            if run is None:
                black, white = key
                pixels = bytearray()
                for p in range(step):
                    b, g, r = stripes[(phase + p) % 3] if "mask" in parts else (0, 0, 0)
                    tint = max(b, g, r)
                    alpha = white + (255 - white) * (black + (255 - black) * tint / 255) / 255
                    pixels += bytes((min(255, white + b), min(255, white + g), min(255, white + r), round(max(alpha, white + tint if tint else white))))
                run = cache[(key, phase)] = bytes(pixels)
            row += run
        rows.append(bytes(row[:w * 4]))
    return b"".join(rows)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG), ("planes", W.WORD), ("bits", W.WORD),
                ("compression", W.DWORD), ("image", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG),
                ("used", W.DWORD), ("important", W.DWORD)]


class Sheet:
    """The overlay window for one game. Make it, place it and close it all from the same thread."""

    def __init__(self, game):
        H = ctypes.c_void_p
        self.user, self.gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        user, gdi = self.user, self.gdi

        def declare(function, result, *args):
            function.restype, function.argtypes = result, args

        declare(user.CreateWindowExW, W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, ctypes.c_int, W.HWND, H, H, H)
        declare(user.DestroyWindow, W.BOOL, W.HWND)
        declare(user.ShowWindow, W.BOOL, W.HWND, ctypes.c_int)
        declare(user.GetDC, H, W.HWND)
        declare(user.ReleaseDC, ctypes.c_int, W.HWND, H)
        declare(user.UpdateLayeredWindow, W.BOOL, W.HWND, H, H, H, H, H, W.DWORD, H, W.DWORD)
        declare(user.PeekMessageW, W.BOOL, H, W.HWND, W.UINT, W.UINT, W.UINT)
        declare(user.DispatchMessageW, ctypes.c_ssize_t, H)
        declare(gdi.CreateCompatibleDC, H, H)
        declare(gdi.CreateDIBSection, H, H, H, W.UINT, H, H, W.DWORD)
        declare(gdi.SelectObject, H, H, H)
        declare(gdi.DeleteObject, W.BOOL, H)
        declare(gdi.DeleteDC, W.BOOL, H)
        # layered, lets clicks through, no taskbar button, never takes the keyboard
        style = 0x00080000 | 0x00000020 | 0x00000080 | 0x08000000
        self.window = user.CreateWindowExW(style, "STATIC", None, 0x80000000, 0, 0, 1, 1, game, None, None, None)
        self.shown, self.drawn = False, None

    def place(self, rect, parts):
        """Cover `rect` (left, top, width, height on the desktop); with no parts, get out of the way."""
        message = W.MSG()
        while self.user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self.user.DispatchMessageW(ctypes.byref(message))
        parts = tuple(p for p in PARTS if p in parts)
        if not parts or not rect:
            if self.shown:
                self.user.ShowWindow(self.window, 0)
                self.shown = False
            return
        if (rect, parts) != self.drawn:
            self.draw(rect, parts)
            self.drawn = (rect, parts)
        if not self.shown:
            self.user.ShowWindow(self.window, 8)  # show without taking the keyboard from the game
            self.shown = True

    def draw(self, rect, parts):
        left, top, w, h = rect
        pixels = paint(w, h, parts)
        header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32)
        bits = ctypes.c_void_p()
        screen = self.user.GetDC(None)
        memory = self.gdi.CreateCompatibleDC(screen)
        bitmap = self.gdi.CreateDIBSection(screen, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        try:
            if bitmap:
                ctypes.memmove(bits, pixels, len(pixels))
                before = self.gdi.SelectObject(memory, bitmap)
                position, size, origin = W.POINT(left, top), W.SIZE(w, h), W.POINT(0, 0)
                blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)  # use each pixel's own see-throughness
                self.user.UpdateLayeredWindow(self.window, screen, ctypes.byref(position), ctypes.byref(size), memory,
                                              ctypes.byref(origin), 0, ctypes.byref(blend), 2)
                self.gdi.SelectObject(memory, before)
        finally:
            if bitmap:
                self.gdi.DeleteObject(bitmap)
            self.gdi.DeleteDC(memory)
            self.user.ReleaseDC(None, screen)

    def close(self):
        if self.window:
            self.user.DestroyWindow(self.window)
            self.window = None
