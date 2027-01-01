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
A controller works the menus too: D-pad or left stick moves, **A** selects, **B** goes back, **Y** stars a game,
**LB/RB** step through your systems, **Start** opens the settings and **Select** jumps to the buttons on the TV.

**Sound**, in Settings, has one game volume and one for each console. It moves the emulator's own slider in the
Windows volume mixer, so the rest of your PC is not affected.
**Eject Game** and **Esc** ask before ejecting. **CRT effects and glare over games**, in Settings, lays scanlines,
curve and glare over the running game; it is off unless you switch it on.

**Phone saves (experimental).** Sending saves back to the phone has not been tried with a real account. If the Delta emulator on your phone syncs to Dropbox, and Dropbox is on this PC, a newer
in-game save from the phone is loaded before a game starts (Game Boy, GBC, GBA, DS, NES, SNES). Sending PC
saves back needs a free Dropbox app of your own, connected once in Settings. Whatever gets overwritten is
kept in `save-backups`. Delta also copies your games to Dropbox, which can fill a free account.

**Keyboard** keys are set up the first time you play on each emulator. **WASD** moves and **Q/E** are the
shoulders everywhere. Keys you change afterwards in an emulator stay changed.

- **GB, GBC, GBA, DS, 3DS:** arrows are the face buttons (**Down** A, **Right** B, **Left** X, **Up** Y),
  **C** Start, **Z** Select. **Tab** or the controller's right trigger switches fast forward on and off (on 3DS, Tab only).
- **Other consoles:** **I J K L** are the face buttons where they sit on a pad (**L** is Nintendo's A, **K** is
  PlayStation's Cross), **Enter** Start, **Backspace** Select, arrows the D-pad, **T F G H** the second stick
  or C buttons, **Space** Z (N64, GameCube), **1/3** the PlayStation triggers. N64 uses the keyboard only while
  no controller is plugged in. Wii is not covered.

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

**Games on your phone.** If there is a folder called `Delta Games` in iCloud Drive, games that the Delta app
can play are copied into it whenever the arcade starts or scans.

**Search whole PC** looks through every drive for games and emulators and adds the folders it finds. It only
reads, and it doesn't install emulators.

- `rom_folders`: where your games are (read only; zips are unpacked into `cache/`)
- `skip_folders`: folder names to ignore
- `emulators`: force a path for a system, e.g. `{"snes": "C:/Emulators/snes9x/snes9x.exe"}`
- `emulator_folders`: extra places to look for emulators

Emulators are found automatically in Program Files and `C:\Emulators`.

## Box art

**Scan for games** fetches box art for anything that has none. To do it by hand, `python get_covers.py` (or `python\python.exe get_covers.py`) downloads art from the libretro thumbnail library into `covers/`.
Only game titles are sent. You can also drop your own images there, named like the game file.
