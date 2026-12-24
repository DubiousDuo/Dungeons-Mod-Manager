"""Keep Custom Realms' list of maps (the diamonds) the same as the map paks that are turned on.

A map made in Dungeons Designer is a .pak with a small file inside, data/designer/<level>.json, naming the map: its
name, the mission number it is started as, its level file and its words. Turned on, its diamond is listed; turned off or
removed, the diamond goes. Lines in the list that are not for a map of the Designer's are left alone.
"""
import json
from pathlib import Path

import gamepak
import paks

FOLDER = "dungeons/content/data/designer/"
PREFIX = "designer_"                        # the level file names of the Designer's maps
FIELDS = ("name", "story_title", "story")


def read(pak):
    """The map files in one pak: [{"name", "number", "level", ...}], each checked."""
    found = []
    for path in paks.file_names(pak) or []:
        if not (path.lower().startswith(FOLDER) and path.lower().endswith(".json")):
            continue
        try:
            entries, shape = gamepak.read_index(pak, None)
            entry = next(e for n, e in entries.items() if n.lower().endswith(path.lower()))
            with open(pak, "rb") as file:
                made = json.loads(gamepak.read_data(file, entry, shape, None).decode("utf-8"))
            if (isinstance(made.get("name"), str) and isinstance(made.get("number"), int)
                    and str(made.get("level", "")).startswith(PREFIX) and "/" not in made["level"]
                    and "\\" not in made["level"] and isinstance(made.get("words") or {}, dict)):
                found.append({**made, "pak": Path(pak).stem})
        except Exception:                       # any odd pak is skipped
            continue
    return found


def clean(text):
    return " ".join(str(text).replace("|", " ").split())


def line_for(made):
    own = f"{clean(made['name']) or made['level']} | {made['number']} | {made['level']}"
    trial = made.get("trial")
    if isinstance(trial, str) and trial and not {"|", "\n", "\r"} & set(trial):
        own += " | " + trial
    return own


def level_of(line):
    parts = [p.strip() for p in line.split("|")]
    return parts[2] if len(parts) > 2 and not line.lstrip().startswith("#") else None


def read_lines(path):
    """The lines of a list the player may have saved with another editor. [] if there is none."""
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace").splitlines()
    try:
        return raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return raw.decode("mbcs", errors="replace").splitlines()        # saved as ANSI


def sync(realms, maps):
    """Make maps.txt and texts.txt in the Custom Realms folder list exactly the maps of `maps` among the Designer's
    own. Returns True if a file changed. maps: what read() gave for each turned-on pak, in the order they should list."""
    wanted = {made["level"]: made for made in maps}
    changed = False
    # maps.txt: one line a map. Other lines stay where they are.
    old = read_lines(realms / "maps.txt")
    kept = [line for line in old if line.strip() and not (level_of(line) or "").startswith(PREFIX)]
    lines = kept + [line_for(made) for made in wanted.values()]
    # texts.txt: "level|field|words", for the maps with a number of their own (200 or more)
    said = read_lines(realms / "texts.txt")
    words = [line for line in said if line.strip() and not line.partition("|")[0].startswith(PREFIX)]
    for level, made in wanted.items():
        if made["number"] < 200:
            continue
        for field in FIELDS:
            text = clean((made.get("words") or {}).get(field) or "")
            if text:
                words.append(f"{level}|{field}|{text}")
    for name, new, before in (("maps.txt", lines, old), ("texts.txt", words, said)):
        if new != [line for line in before if line.strip()]:
            (realms / name).write_text("".join(line + "\n" for line in new), encoding="utf-8")
            changed = True
    return changed


def same_number(maps):
    """Groups of maps that use the same mission number (the game could not tell them apart): [[names]]."""
    by = {}
    for made in maps:
        by.setdefault(made["number"], []).append(made["name"])
    return [names for names in by.values() if len(names) > 1]
