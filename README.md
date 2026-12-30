# Classics Arcade

One launcher for the game files and emulators already on your Windows PC.
No games, emulators or box art are included.

## Run it

You don't need to install anything first. If Python 3.10 or newer is on your PC, the launcher
uses it. If not, it downloads a private copy from python.org into the `python` folder, and
removes that copy again if you install Python later.

Double-click `Start Classics Arcade.bat`. The screen is framed like an old TV; turn the
**Settings** knob to change the TV style, switch the frame or screen glare off, or pick which old-TV effects you want (scanlines, phosphor stripes, glow, curve, color fringing, grain, flicker).

## As an app

With Python installed, double-click `app.pyw` (or make a shortcut to it with `icon.ico`). The arcade
opens in its own window with no console, and switches off when you close the window.

## Playing on the arcade's screen

Games from mGBA, Project64, Mesen, ares, melonDS, Dolphin, PCSX2 and DuckStation play on the arcade's own
screen: a burst of
static, the input switches to VIDEO 1, a boot clip plays, then the game starts. **Eject Game** on the TV
switches back to the library.
While you play, the screen takes the game's own shape inside a thin bezel, so there are no black bars.
**Controllers**, on the main screen, maps your pad into every emulator at once (each settings file
is first copied to `*.before-arcade-controls`), or opens any emulator so you can change buttons. While you play,
**Controls & settings** uncovers the emulator's menu bar at the top of the screen (**Hide menus** covers it again).
PCSX2, DuckStation and Dolphin hide theirs while playing, so for those the game closes and the emulator
opens by itself. **Fullscreen** fills the monitor (Esc leaves). Switch it on before starting an N64 game: Project64 draws
at the size it started with.

**Real boot animations** come from each console's BIOS, which you supply from your own hardware. Put the
files in a `bios` folder here, or list your folder as `"bios_folders"` in `config.json`: `gb_bios.bin`,
`gbc_bios.bin`, `gba_bios.bin`, `bios7.bin` + `bios9.bin` + `firmware.bin` (DS), `IPL.bin` (GameCube).
PlayStation and PS2 use the BIOS set up in their emulator. NES, SNES, N64 and Genesis never had one. The
DS starts at its own menu, as the real one did: click past the warning, then click the game.

To use your own boot clips, put them in an `intros` folder, named by system: `gb.mp4`, `gbc.mp4`, `gba.mp4`,
`n64.mp4` (or `.webm`). Without a clip you get a title card. Click to skip either one.

## Updates

When a newer version is out, an **Update** button appears at the top of the arcade. Click it and
the arcade updates and restarts. Your `config.json`, games, box art and saved lists are not touched.
The check asks GitHub for the version number and sends nothing about you or your games.

To release an update, raise the number in `VERSION` and push to `main`.

## Set it up

The first run writes `config.json`. To choose your folders yourself, copy
`config.example.json` to `config.json` and edit it, then press **Scan for games**.

- `rom_folders`: where your games are (read only; zips are unpacked into `cache/`)
- `skip_folders`: folder names to ignore
- `emulators`: force a path for a system, e.g. `{"snes": "C:/Emulators/snes9x/snes9x.exe"}`
- `emulator_folders`: extra places to look for emulators

Emulators are found automatically in Program Files and `C:\Emulators`.

## Box art

**Scan for games** fetches box art for anything that has none. To do it by hand, `python get_covers.py` (or `python\python.exe get_covers.py`) downloads art from the libretro thumbnail library into `covers/`.
Only game titles are sent. You can also drop your own images there, named like the game file.
