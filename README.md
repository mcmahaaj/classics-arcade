# Classics Arcade

One launcher for the game files and emulators already on your Windows PC.
No games, emulators or box art are included.

## Run it

You don't need to install anything first. If Python 3.10 or newer is on your PC, the launcher
uses it. If not, it downloads a private copy from python.org into the `python` folder, and
removes that copy again if you install Python later.

Double-click `Start Classics Arcade.bat`. The screen is framed like an old TV; turn the
**Settings** knob to change the TV style or switch the frame and CRT effect off.

## Playing inside the TV

Game Boy, Game Boy Color, GBA (mGBA) and N64 (Project64) games open inside the TV. To open them
without it, choose **No TV border** in Settings. The arcade's CRT effect is never applied to games. The **Settings** knob under the screen changes the look while you play: TV style, your own
cabinet and trim colors, and the speaker grille. Press **Eject game**, or close the emulator as usual, to come back. Other systems open in
their own window.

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

`python get_covers.py` (or `python\python.exe get_covers.py`) downloads art from the libretro thumbnail library into `covers/`.
Only game titles are sent. You can also drop your own images there, named like the game file.
