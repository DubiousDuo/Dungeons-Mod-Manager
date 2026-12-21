"""Combine the game's text from several .pak mods, before the game starts.

The game uses one text file (Game.locres) for a language, from the one pak that wins, so a second mod that changes
words wipes out the first. Here the text files of all the turned-on mods are compared with the game's own, their changes
are put together in a pak of its own that wins over them all, and where two mods give the same word different text,
that is reported. The game's own text file is locked, so it needs the player's key once (and is then kept on this PC).
"""
import hashlib
from pathlib import Path

import gamepak
import locres
import paks

MERGED = "zz_DMM_MergedText_9999_P"         # "_P" and a high number: the game prefers it over every other pak
INSIDE = "dungeons/content/localization/"


class NeedsKey(Exception):
    """The game's own text file is needed, and it is locked."""


def normal(name):
    while name.startswith("../"):
        name = name[3:]
    return name.lstrip("/")


def holders(folder, names):
    """Each text file that two or more of these paks hold: {path: [pak names, the one the game prefers last]}."""
    found = {}
    for name in names:
        for path in paks.file_names(Path(folder) / (name + ".pak")) or []:
            if path.lower().startswith(INSIDE) and path.lower().endswith(".locres"):
                found.setdefault(path.lower(), (path, []))[1].append(name)
    return {path: sorted(list_, key=paks.priority) for path, list_ in found.values() if len(list_) > 1}


def read_from(pak, path):
    """The bytes of one file in a mod's pak (which is not locked)."""
    entries, shape = gamepak.read_index(pak, None)
    for name, entry in entries.items():
        if normal(name).lower() == path.lower():
            with open(pak, "rb") as file:
                return gamepak.read_data(file, entry, shape, None)
    raise ValueError(f"{path} is not in {Path(pak).name}")


def signature(root):
    """Changes whenever the game's own paks do (an update), so the kept copy of its text is not used after one."""
    parts = []
    for pak in gamepak.find_paks(root):
        info = pak.stat()
        parts.append(f"{pak.name}:{info.st_size}:{info.st_mtime_ns}")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()


def stock(root, path, home, key):
    """The game's own copy of a text file. It comes from the copy kept in `home` or, if there is none for this version
    of the game, from the game's locked paks with `key` (raises NeedsKey without one, ValueError if it is wrong)."""
    kept = Path(home) / "game_text" / (hashlib.sha1(path.lower().encode()).hexdigest()[:16] + ".locres")
    stamp = kept.with_suffix(".stamp")
    here = signature(root)
    try:
        if kept.is_file() and stamp.read_text(encoding="utf-8") == here:
            return kept.read_bytes()
    except OSError:
        pass
    if not key:
        raise NeedsKey()
    secret = gamepak.parse_key(key)
    data = None
    for pak in gamepak.find_paks(root):                 # a patch pak comes after the one it patches
        entries, shape = gamepak.read_index(pak, secret)
        for name, entry in entries.items():
            if normal(name).lower() == path.lower():
                with open(pak, "rb") as file:
                    data = gamepak.read_data(file, entry, shape, gamepak.Aes(secret) if entry["locked"] else None)
    if data is None:
        raise ValueError(f"The game's own files have no {path}.")
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(data)
    stamp.write_text(here, encoding="utf-8")
    return data


def plan(root, folder, names, home, key):
    """What to do about the text files of the turned-on paks `names`:
    {"files": {path: bytes} to put in the merged pak, "merged": [{"path", "paks"}], "clashes": [...],
     "problems": [words], "covered": [paths dealt with here], "key": None, ("needed" or "wrong", words)}."""
    out = {"files": {}, "merged": [], "clashes": [], "problems": [], "key": None, "covered": []}
    for path, who in holders(folder, [n for n in names if n != MERGED]).items():
        out["covered"].append(path)                     # reported here, so the plain "same file" warning is not needed
        mods, trouble = [], None
        for name in who:
            try:
                table, _ = locres.parse(read_from(Path(folder) / (name + ".pak"), path))
                mods.append((name, table))
            except (ValueError, OSError) as problem:
                trouble = f"{name}'s text file can't be read ({problem})"
                break
        if trouble:
            out["problems"].append(f"{trouble}, so the mods' text could not be combined; the game will use {who[-1]}'s.")
            continue
        try:
            own, magic = locres.parse(stock(root, path, home, key))
        except NeedsKey:
            out["key"] = ("needed", "These mods " + ", ".join(who[:-1]) + (" and " if len(who) > 1 else "") + who[-1]
                          + " each change the game's words. Without help, the game uses only one of them and the "
                          "others' changes disappear. To combine them, the Manager has to compare them with the "
                          "game's own text, which is locked with your game's key.")
            continue
        except (ValueError, OSError) as problem:
            out["key"] = ("wrong", str(problem))
            continue
        layers = [(name, locres.changes(own, table)) for name, table in mods]
        table, clashes = locres.combine(own, layers)
        out["files"][path] = locres.write(table, magic)
        out["merged"].append({"path": path, "paks": who, "changes": sum(len(c) for _, c in layers)})
        out["clashes"] += [dict(c, path=path) for c in clashes]
    return out


def apply(folder, found):
    """Put the merged pak in the folder, or take it away when nothing needs combining. True if it changed."""
    target = Path(folder) / (MERGED + ".pak")
    if not found["files"]:
        if target.exists():
            target.unlink()
            return True
        return False
    Path(folder).mkdir(parents=True, exist_ok=True)
    fresh = Path(folder) / (MERGED + ".new")
    gamepak.write_pak(fresh, found["files"])
    try:
        if target.exists() and target.read_bytes() == fresh.read_bytes():
            return False
        fresh.replace(target)
        return True
    finally:
        fresh.unlink(missing_ok=True)
