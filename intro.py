"""The loading clip: a video shown while the Lua mods load, in place of the game's Mojang splash.

Before a launch with Lua mods, install() moves the game's mojang_splash1080.mp4 to a backup folder, puts the clip under
that name and adds two lines to the game's Game.ini. After the game closes, restore() undoes exactly that. Everything is
written to a state file first, so a crash half way leaves something restore() can still finish. Standard library only.
"""
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

MOVIE = "mojang_splash1080"
SECTION = "[/Script/MoviePlayer.MoviePlayerSettings]"
LINES = ["!StartupMovies=ClearArray", "+StartupMovies=" + MOVIE]
STATE = "intro state.json"
BACKUPS = "intro backup"


def ini_path():
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Dungeons" / "Saved" / "Config" / "WindowsNoEditor" / "Game.ini"


def movie_path(game_root):
    return Path(game_root) / "Dungeons" / "Content" / "Movies" / (MOVIE + ".mp4")


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---- the ini file: text in, text out, so it can be checked without a game

def read_text(path):
    """(text, encoding). The file is written back the way it was found."""
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


def write_text(path, text, encoding):
    Path(path).write_bytes(text.encode(encoding))


def _section_bounds(lines):
    """(first line of the section, one past its last line), or None."""
    start = next((i for i, line in enumerate(lines) if line.strip().lower() == SECTION.lower()), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    return start, end


def add_lines(text):
    """(new text, the lines added, whether the section had to be created). The two lines go at the bottom of
    [/Script/MoviePlayer.MoviePlayerSettings]; a line already there is left alone. Nothing else changes."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    bounds = _section_bounds(lines)
    created = 0 if bounds else 1                # 2: made it, with a blank line ahead of it
    if created:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        if lines and lines[-1].strip():
            lines.append(newline)
            created = 2
        lines.append(SECTION + newline)
        bounds = (len(lines) - 1, len(lines))
    start, end = bounds
    present = {line.strip().lower() for line in lines[start:end]}
    added = [line for line in LINES if line.lower() not in present]
    at = end
    while at > start + 1 and not lines[at - 1].strip():
        at -= 1                                 # above the blank lines that end the section
    if at > start and not lines[at - 1].endswith(("\n", "\r")):
        lines[at - 1] += newline
    lines[at:at] = [line + newline for line in added]
    return "".join(lines), added, created


def remove_lines(text, added, created):
    """The text without the lines add_lines() put there (and without the section, if it made it and it is now empty)."""
    lines = text.splitlines(keepends=True)
    bounds = _section_bounds(lines)
    if bounds is None:
        return text
    start, end = bounds
    drop = {line.lower() for line in added}
    kept = [line for line in lines[start + 1:end] if line.strip().lower() not in drop]
    lines[start + 1:end] = kept
    if created and not any(line.strip() for line in kept):
        del lines[start:start + 1 + len(kept)]
        if created == 2 and start > 0 and not lines[start - 1].strip():
            del lines[start - 1]                # the blank line that was put ahead of the section
    return "".join(lines)


# ---- the files

def _state_file(home):
    return Path(home) / STATE


def installed(home):
    return _state_file(home).is_file()


def install(game_root, clip, home):
    """Put the clip in. Returns a sentence for the player, or "" if there is nothing to do."""
    clip, home = Path(clip), Path(home)
    if not clip.is_file():
        return ""
    movie = movie_path(game_root)
    if not movie.is_file():
        return "The loading clip was skipped: the game's " + movie.name + " was not found."
    if installed(home):
        restore(home)                           # something left from a game that did not end cleanly
    if installed(home):
        return "The loading clip was skipped: the last one could not be taken out yet."
    ini = ini_path()
    backups = home / BACKUPS
    backups.mkdir(parents=True, exist_ok=True)
    if ini.is_file() and not (backups / "Game.ini.before").exists():
        shutil.copyfile(ini, backups / "Game.ini.before")        # the file as it was before our first change
    backup = backups / movie.name
    if backup.exists():
        backup = backups / f"{movie.stem} {time.strftime('%Y-%m-%d %H%M%S')}.mp4"
    state = {"movie": str(movie), "backup": str(backup), "clip_sha": sha(clip), "ini": str(ini),
             "added": [], "created": False}
    fresh = movie.with_name(movie.name + ".new")        # whole before anything is moved
    try:
        shutil.copyfile(clip, fresh)
    except OSError:
        fresh.unlink(missing_ok=True)
        raise
    _state_file(home).write_text(json.dumps(state, indent=2), encoding="utf-8")   # first, so a crash can be undone
    try:
        shutil.move(str(movie), str(backup))
        os.replace(fresh, movie)
        ini.parent.mkdir(parents=True, exist_ok=True)
        text, encoding = read_text(ini) if ini.is_file() else ("", "utf-8")
        text, state["added"], state["created"] = add_lines(text)
        write_text(ini, text, encoding)
        _state_file(home).write_text(json.dumps(state, indent=2), encoding="utf-8")
    except Exception:
        restore(home)                           # undo what was done, then let the caller report it
        raise
    return "The loading clip is in place; it comes out again when the game closes."


def put_back(backup, movie):
    """Whole or not at all: the two can be on different drives, where moving is copying."""
    fresh = movie.with_name(movie.name + ".new")
    try:
        shutil.copyfile(backup, fresh)
        os.replace(fresh, movie)
    except OSError:
        fresh.unlink(missing_ok=True)
        raise
    backup.unlink()


def restore(home):
    """Take it out again, only what is ours. Returns a sentence, or "" if nothing was installed."""
    home = Path(home)
    path = _state_file(home)
    if not path.is_file():
        return ""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "The loading clip's record could not be read, so nothing was put back."
    notes, clean = [], True
    movie, backup = Path(state["movie"]), Path(state["backup"])
    try:
        ours = movie.is_file() and sha(movie) == state["clip_sha"]
        if ours and backup.is_file():
            put_back(backup, movie)
        elif ours:
            notes.append("The original " + movie.name + " is not in the backup folder: verify the game's files in Steam.")
        elif not movie.exists() and backup.is_file():
            put_back(backup, movie)
        elif movie.exists():
            notes.append(movie.name + " was changed by something else (an update?), so it was left as it is. "
                         "The original is kept in " + str(backup.parent) + ".")
    except OSError as problem:
        clean = False
        notes.append("Could not put the splash movie back yet (" + str(problem) + ").")
    ini = Path(state["ini"])
    try:
        if ini.is_file() and (state.get("added") or state.get("created")):
            text, encoding = read_text(ini)
            write_text(ini, remove_lines(text, state.get("added", []), state.get("created", False)), encoding)
    except OSError as problem:
        clean = False
        notes.append("Could not clean Game.ini yet (" + str(problem) + ").")
    if clean:
        path.unlink()
    return " ".join(notes) or "The loading clip is out and the game's own files are back."
