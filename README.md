# Classics Arcade

One launcher for the game files and emulators already on your Windows PC.
No games, emulators or box art are included.

## Run it

You need Python 3.10 or newer.

- `Start Classics Arcade (Safe).bat`: simple streaming-style screen (`/safe`)
- `Start Classics Arcade.bat`: game grid with a 3D 90s bedroom behind it (`/`)

The bedroom screen loads three.js from a CDN, so it needs an internet connection.

## Set it up

The first run writes `config.json`. To choose your folders yourself, copy
`config.example.json` to `config.json` and edit it, then press **Rescan**.

- `rom_folders`: where your games are (read only; zips are unpacked into `cache/`)
- `skip_folders`: folder names to ignore
- `emulators`: force a path for a system, e.g. `{"snes": "C:/Emulators/snes9x/snes9x.exe"}`
- `emulator_folders`: extra places to look for emulators

Emulators are found automatically in Program Files and `C:\Emulators`.

## Box art

`python get_covers.py` downloads art from the libretro thumbnail library into `covers/`.
Only game titles are sent. You can also drop your own images there, named like the game file.
