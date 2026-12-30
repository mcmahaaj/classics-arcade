"""Fetch box art for your library from thumbnails.libretro.com into covers/<system>/.

Run:  python get_covers.py      (only fetches what is missing)
Only game titles are sent to the site. Add fixes for stubborn names to ALIASES.
"""
import difflib
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import arcade

BASE = "https://thumbnails.libretro.com/"
FOLDERS = {
    "nes": ["Nintendo - Nintendo Entertainment System", "Nintendo - Family Computer Disk System"],
    "snes": ["Nintendo - Super Nintendo Entertainment System"],
    "n64": ["Nintendo - Nintendo 64", "Nintendo - Super Nintendo Entertainment System"],
    "gb": ["Nintendo - Game Boy", "Nintendo - Game Boy Color"],
    "gbc": ["Nintendo - Game Boy Color", "Nintendo - Game Boy"],
    "gba": ["Nintendo - Game Boy Advance"],
    "nds": ["Nintendo - Nintendo DS"],
    "gc": ["Nintendo - GameCube"],
    "genesis": ["Sega - Mega Drive - Genesis", "Sega - 32X"],
    "ps1": ["Sony - PlayStation"],
    "ps2": ["Sony - PlayStation 2"],
}
# (system, your title): name on the site, for spellings that differ
ALIASES = {
    ("gba", "Final Fantasy IV"): "Final Fantasy IV Advance",
    ("gba", "Wario Ware Inc"): "WarioWare, Inc. - Mega Microgame$!",
    ("genesis", "Knuckles Chaotix 32X"): "Knuckles' Chaotix",
    ("genesis", "Sonic and Knuckles & Sonic 1"): "Sonic & Knuckles + Sonic The Hedgehog",
    ("genesis", "Sonic and Knuckles & Sonic 2"): "Sonic & Knuckles + Sonic The Hedgehog 2",
    ("genesis", "Sonic and Knuckles & Sonic 3"): "Sonic & Knuckles + Sonic The Hedgehog 3",
    ("genesis", "Spider-Man and Venom - Separation Anxiety"): "Venom - Spider-Man - Separation Anxiety",
    ("nds", "Final Fantasy Tactics A2"): "Final Fantasy Tactics A2 - Grimoire of the Rift",
    ("nds", "Kingdom Hearts - 368-2 Days"): "Kingdom Hearts - 358-2 Days",
    ("nds", "Legend of Spyro - Shadow Legacy"): "Spyro - Shadow Legacy",
    ("snes", "Dragon Quest 1 & 2"): "Dragon Quest I & II",
    ("snes", "Dragon Quest 3"): "Dragon Quest III - The Seeds of Salvation",
    ("snes", "Dragon Quest 5"): "Dragon Quest V - Hand of the Heavenly Bride",
    ("n64", "Super Mario 64 - Shindou Edition"): "Super Mario 64",
    ("nds", "Castlevania - Order of Ecclessia"): "Castlevania - Order of Ecclesia",
    ("genesis", "ECCO"): "Ecco the Dolphin",
    ("nes", "zelda"): "The Legend of Zelda",
    ("nes", "DonkeyKongJr"): "Donkey Kong Jr.",
    ("gba", "The Legend Of Zelda - A Link To The Past"): "The Legend of Zelda - A Link to the Past & Four Swords",
}
# Fan-made hacks have no box of their own: they borrow the box of the game they were built on.
for title in ("Pokemon - Emerald Randolocke", "Pokemon - Heart and Soul", "Pokemon SORS"):
    ALIASES["gba", title] = "Pokemon - Emerald Version"
for title in ("Pokemon Chaos Black", "Pokemon Flora", "Pokemon Gaia", "Pokemon Shiny Gold Sigma", "Pokemon Unbound"):
    ALIASES["gba", title] = "Pokemon - FireRed Version"
ALIASES["gc", "Pokemon XG"] = "Pokemon XD - Gale of Darkness"
ALIASES["nds", "Pokémon HeartGold Generations"] = "Pokemon - HeartGold Version"
for title in ("The Legend of Zelda - The Sealed Palace", "The Legend of Zelda - Voyager of Time", "The Legend of Zelda – Sands of Time Romhack"):
    ALIASES["n64", title] = "The Legend of Zelda - Ocarina of Time"
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "cover-fetcher"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def key(title):
    title = title.replace("&", " and ").replace("é", "e")
    title = re.sub(r"\b(the|version)\b", " ", title, flags=re.I)
    words = re.findall(r"[a-z0-9]+", title.lower().replace("'", ""))
    return " ".join(ROMAN.get(w, w) for w in words)


def rank(name):
    """Lower is better: a plain US release first, betas and demos last."""
    bad = bool(re.search(r"Beta|Demo|Proto|Sample|Kiosk|Pirate|Hack|Virtual Console|Video|Developer|e-Reader", name))
    region = 0 if "(USA" in name else 1 if "(World" in name else 2 if "(Europe" in name else 3
    return bad, region, len(name)


def index(folder):
    page = fetch(BASE + urllib.parse.quote(folder) + "/Named_Boxarts/").decode("utf-8", "replace")
    names = {}
    for href in re.findall(r'href="([^"?]+\.png)"', page):
        name = urllib.parse.unquote(href)
        # The site writes "&" as "_" in file names.
        names.setdefault(key(arcade.clean_title(name[:-4].replace(" _ ", " & "))), []).append((folder, name))
    return {k: min(v, key=lambda item: rank(item[1])) for k, v in names.items()}


def match(system, title, table):
    wanted = key(ALIASES.get((system, title), title))
    if wanted in table:
        return table[wanted]
    squashed = {k.replace(" ", ""): v for k, v in table.items()}
    if wanted.replace(" ", "") in squashed:
        return squashed[wanted.replace(" ", "")]
    digits = re.findall(r"\d+", wanted)
    same = [k for k in table if re.findall(r"\d+", k) == digits]  # never swap a sequel
    # A longer official name, e.g. a missing subtitle; only if there is exactly one.
    longer = [k for k in same if k.startswith(wanted + " ")]
    if len(longer) == 1:
        return table[longer[0]]
    close = difflib.get_close_matches(wanted, same, 1, 0.92)
    return table[close[0]] if close else None


def get_missing(games, dry_run=False):
    """Fetch box art for every game that has none. Returns (saved, failed, unmatched)."""
    tables, jobs, missing, failed = {}, [], [], []
    for game in sorted(games, key=lambda g: (g["system"], g["title"])):
        sid = game["system"]
        target = arcade.COVERS / sid / (Path(game["file"]).stem + ".png")
        if game["cover"] or sid not in FOLDERS:
            continue
        hit = None
        for folder in FOLDERS[sid]:
            if folder not in tables:
                try:
                    tables[folder] = index(folder)
                except OSError as error:  # offline, or the site is down
                    failed.append(f"{folder}: {error}")
                    tables[folder] = {}
            hit = match(sid, game["title"], tables[folder])
            if hit:
                break
        if hit:
            jobs.append((hit, target, game["title"]))
        else:
            missing.append(f"{sid}: {game['title']}")

    def save(job):
        (folder, name), target, title = job
        try:
            url = BASE + urllib.parse.quote(f"{folder}/Named_Boxarts/{name}")
            data = fetch(url)
            # The site stores some duplicates as tiny text files naming the real picture.
            if not data.startswith(b"\x89PNG"):
                data = fetch(urllib.parse.urljoin(url, urllib.parse.quote(data.decode().strip())))
            if not data.startswith(b"\x89PNG"):
                return f"{title}: not an image"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except Exception as error:
            return f"{title}: {error}"

    if dry_run:
        return len(jobs), failed, missing
    with ThreadPoolExecutor(6) as pool:
        errors = [f for f in pool.map(save, jobs) if f]
    return len(jobs) - len(errors), failed + errors, missing


def main():
    games = arcade.scan(arcade.load_config()).values()
    saved, failed, missing = get_missing(games, "--dry-run" in sys.argv)
    print("failed:", len(failed), *failed[:20], sep="\n  ")
    print("matched:", saved)
    print("no match:", len(missing), *missing, sep="\n  ")


if __name__ == "__main__":
    main()
