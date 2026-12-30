"""Dungeons Mod Manager: turn .pak, Lua and DLL mods on and off, add new ones, and start the game.

Standard library only, apart from the window. A small web page served to this PC alone (127.0.0.1) and shown in its own window (by
pywebview, using Windows' Edge engine), or in the browser where that cannot be done. Turning a mod off renames or removes a
marker. A mod you delete goes to the Recycle Bin.
"""
import argparse
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import caution
import guide
import intro
import maplist
import paks
import textmerge

FROZEN = getattr(sys, "frozen", False)      # running as the built .exe
HERE = Path(__file__).resolve().parent      # the manager's own files; in the .exe, where they get unpacked to
HOME = Path(sys.executable).resolve().parent if FROZEN else HERE     # what is kept between runs goes here
SETTINGS = HOME / "settings.json"
VERSION = "1.4"
EXE = "Dungeons-Win64-Shipping.exe"
STEAM_ID = "1672970"
FIXES = ["--map-fix", "--world-fix", "--keep-alive", "--at-menu"]


def loading_clip():
    """The video shown while Lua mods load: loading_clip.mp4 beside the manager, else the one built into it."""
    for folder in (HOME, HERE):
        if (folder / "loading_clip.mp4").is_file():
            return folder / "loading_clip.mp4"


EARLY_DEFAULT = False     # early loading is off until it has been tried on more PCs


def early_choice():
    """How the loader should wait: (flag, seconds, note). "--at-menu" is the normal way: UE4SS goes in once the main
    menu is up. "--when-names" is early loading: it goes in as soon as the engine has started, so the mods are ready
    before the Start button. Early loading is a switch on the page. A load_delay.txt beside the manager overrides it,
    for testing: "names 0", "level 1", or just a number of seconds after the game starts."""
    path = HOME / "load_delay.txt"
    note = ""
    if path.is_file():
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            words = text.split()
            flag = {"names": "--when-names", "level": "--when-level"}.get(words[0].lower())
            number = float(words[1] if flag and len(words) > 1 else (0 if flag else words[0]))
            return flag or "--early", max(number, 0.0), f" (load_delay.txt: {text})"
        except (OSError, ValueError, IndexError):
            note = " load_delay.txt was not understood (it should say names 0, or a number), so it was ignored."
    if settings().get("early_load", EARLY_DEFAULT):
        return "--when-names", 0.0, " Early loading: the mods load while the game starts." + note
    return "--at-menu", 0.0, note
# what UE4SS ships with: not the player's mods
BUILT_IN = {"shared", "Keybinds", "BPModLoaderMod", "BPML_GenericFunctions", "CheatManagerEnablerMod",
            "ConsoleCommandsMod", "ConsoleEnablerMod", "SplitScreenMod", "LineTraceMod", "ActorDumperMod",
            "jsbLuaProfilerMod"}
MAX_UPLOAD = 1 << 30
MAGIC = paks.MAGIC
# the official release this was worked out on, and what GitHub says its contents add up to
UE4SS_URL = "https://github.com/UE4SS-RE/RE-UE4SS/releases/download/v4.0.0/UE4SS_v4.0.0.zip"
UE4SS_SHA256 = "251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45"


class Problem(Exception):
    """Something to tell the player."""


def settings():
    try:
        found = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def put(path, data):
    """Write a file whole or not at all: under another name first, so a full disk leaves no half file behind."""
    part = path.with_name(path.name + ".part")
    try:
        part.write_bytes(data)
        os.replace(part, path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


class FileOperation(ctypes.Structure):          # Windows' SHFILEOPSTRUCTW
    _fields_ = [("window", ctypes.c_void_p), ("what", ctypes.c_uint), ("source", ctypes.c_wchar_p), ("target", ctypes.c_wchar_p),
                ("flags", ctypes.c_ushort), ("stopped", ctypes.c_int), ("names", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]


def recycle(path):
    """Send a file or a folder to the Recycle Bin. Where a drive has none, Windows itself asks before deleting for good."""
    DELETE, SILENT, NO_QUESTIONS, TO_BIN, NO_ERRORS, WARN_IF_GONE = 3, 0x4, 0x10, 0x40, 0x400, 0x4000
    job = FileOperation(window=ctypes.windll.user32.GetForegroundWindow(), what=DELETE, source=str(path) + "\0",     # it ends with two zeros
                        flags=SILENT | NO_QUESTIONS | TO_BIN | NO_ERRORS | WARN_IF_GONE)
    failed = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(job))
    if job.stopped and not failed:
        raise Problem("Nothing was deleted.")
    if failed or os.path.lexists(path):
        raise Problem(f"Windows could not delete {path.name}. Close anything that uses it and try again.")


def linked(path):
    """Whether this only points to a file or folder kept somewhere else."""
    return path.is_symlink() or path.is_junction()


def save_settings(**changes):
    put(SETTINGS, json.dumps({**settings(), **changes}, indent=2).encode("utf-8"))


def is_game(folder):
    return (folder / "Dungeons" / "Binaries" / "Win64" / EXE).is_file()


def find_game():
    """The saved folder, or else every Steam library."""
    saved = settings().get("game")
    if saved and is_game(Path(saved)):
        return Path(saved)
    roots = [Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam"), Path(r"C:\Steam")]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            roots.insert(0, Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except (ImportError, OSError):
        pass
    libraries = list(roots)
    for root in roots:
        try:
            text = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        libraries += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    for library in libraries:
        folder = library / "steamapps" / "common" / "MinecraftDungeons"
        if is_game(folder):
            return folder
    return None


def game_folder(chosen):
    """The game's folder, given it, the folder it is in, or any folder inside it. None if it is none of those."""
    return next((f for f in (chosen, chosen / "MinecraftDungeons", *chosen.parents) if is_game(f)), None)


window = None       # the manager's own window; None while the page is in a browser


def pick_folder():
    """The folder chosen in Windows' own dialog, or None if it was closed."""
    if not window:
        raise Problem("Paste the folder's path instead.")
    import webview
    chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
    return chosen[0] if chosen else None


class Game:
    def __init__(self, root):
        self.root = Path(root)
        self.binaries = self.root / "Dungeons" / "Binaries" / "Win64"
        self.paks = self.root / "Dungeons" / "Content" / "Paks" / "~mods"
        self.ue4ss = self.binaries / "ue4ss"
        self.lua = self.ue4ss / "Mods"
        self.proxy = self.binaries / "dwmapi.dll"     # loads UE4SS at startup, which crashes this game

    # ---- what is installed

    def pak_mods(self):
        if not self.paks.is_dir():
            return []
        found = [p for p in self.paks.rglob("*") if p.suffix.lower() in (".pak", ".pakdisabled") and p.is_file()
                 and p.stem != textmerge.MERGED]       # the combined text is the manager's own, not a mod
        return [{"name": p.relative_to(self.paks).with_suffix("").as_posix(), "on": p.suffix.lower() == ".pak", "size": p.stat().st_size,
                 "link": linked(p)}
                for p in sorted(found, key=lambda p: str(p).lower())]

    def mods_txt(self):
        try:
            return (self.lua / "mods.txt").read_bytes().decode("utf-8-sig", errors="surrogateescape")
        except OSError:
            return ""

    def lua_mods(self):
        if not self.lua.is_dir():
            return []
        listed = dict(re.findall(r"^[ \t]*([^;\s:][^:\r\n]*?)[ \t]*:[ \t]*([01])", self.mods_txt(), re.M))
        out = []
        for folder in sorted(self.lua.iterdir(), key=lambda p: p.name.lower()):
            script, dll = (folder / "Scripts" / "main.lua").is_file(), (folder / "dlls" / "main.dll").is_file()
            if folder.name in BUILT_IN or folder.name == caution.MOD or not (script or dll):
                continue
            out.append({"name": folder.name, "dll": dll, "link": linked(folder),
                        "on": (folder / "enabled.txt").exists() or listed.get(folder.name) == "1"})
        return out

    # ---- turning mods on and off

    def set_pak(self, name, on):
        if name not in [m["name"] for m in self.pak_mods()]:
            raise Problem("That mod is no longer there.")
        old = self.paks / (name + (".pakdisabled" if on else ".pak"))
        new = self.paks / (name + (".pak" if on else ".pakdisabled"))
        if not old.exists():
            return
        if new.exists():
            raise Problem(f"{name} is installed twice, on and off. Delete one of them.")
        old.rename(new)

    def set_lua(self, name, on):
        if name not in [m["name"] for m in self.lua_mods()]:
            raise Problem("That mod is no longer there.")
        marker = self.lua / name / "enabled.txt"
        if on:
            marker.touch()
        else:
            marker.unlink(missing_ok=True)
        # a line in mods.txt overrides nothing if the marker is there, so keep the two saying the same
        text = self.mods_txt()
        line = re.compile(r"^([ \t]*" + re.escape(name) + r"[ \t]*:[ \t]*)[01]", re.M)
        if line.search(text):
            (self.lua / "mods.txt").write_bytes(line.sub(lambda m: m[1] + ("1" if on else "0"), text).encode("utf-8", errors="surrogateescape"))

    # ---- deleting mods

    def delete(self, kind, name, on):
        """To the Recycle Bin. Of a mod that is only linked here, just the link goes, never the folder it points to."""
        mods = self.pak_mods() if kind == "pak" else self.lua_mods()
        if not any(m["name"] == name and m["on"] == on for m in mods):
            raise Problem("That mod is no longer there.")
        if running():
            raise Problem("Close the game first.")
        path = self.paks / (name + (".pak" if on else ".pakdisabled")) if kind == "pak" else self.lua / name
        if linked(path):
            home = os.path.realpath(path)
            os.rmdir(path) if path.is_dir() else os.unlink(path)       # neither one follows the link
            said = f"{name} removed. It was a link, so the mod itself is still in {home}."
        else:
            recycle(path)
            said = f"{name} is in the Recycle Bin."
        if kind != "pak":
            text = self.mods_txt()
            left = re.sub(r"(?m)^[ \t]*" + re.escape(name) + r"[ \t]*:[ \t]*[01][^\r\n]*(\r?\n|\Z)", "", text)
            if left != text:
                put(self.lua / "mods.txt", left.encode("utf-8", errors="surrogateescape"))
        return said

    # ---- adding mods

    def install(self, filename, data):
        """A .pak, or a .zip holding .pak files and/or UE4SS mod folders (with Scripts/main.lua or dlls/main.dll)."""
        stem, suffix = os.path.splitext(os.path.basename(filename.replace("\\", "/")))
        if suffix.lower() == ".pak":
            paks, lua = {stem + ".pak": data}, {}
        elif suffix.lower() == ".zip":
            paks, lua = read_zip(stem, data)
        else:
            raise Problem("Only .pak and .zip files can be added. Unpack a .rar or .7z first.")
        if not paks and not lua:
            raise Problem("No mod was found in that file.")
        if lua and not self.ue4ss.is_dir():
            raise Problem("This mod needs UE4SS. Press Install UE4SS first.")
        bad = [n for n, content in paks.items() if MAGIC not in content[-256:]]
        if bad:
            raise Problem("Not a .pak the game can read: " + ", ".join(bad) + ". Download it again.")
        taken = [n for n in paks if (self.paks / n).exists() or (self.paks / (n + "disabled")).exists()]
        taken += [n for n in lua if (self.lua / n).exists()]
        if taken:
            raise Problem("Already installed: " + ", ".join(taken) + ". Delete the old one first.")
        for name, content in paks.items():
            self.paks.mkdir(parents=True, exist_ok=True)
            put(self.paks / name, content)
        for name, files in lua.items():
            try:
                for path, content in files.items():
                    target = self.lua / name / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                (self.lua / name / "enabled.txt").touch()
            except OSError:
                shutil.rmtree(self.lua / name, ignore_errors=True)      # it was not there before this
                raise
        return "Added " + ", ".join([n[:-4] for n in paks] + list(lua)) + "."

    def open_folder(self, kind):
        """Show the .pak or Lua and DLL mods folder in Explorer. Only these two: the page cannot name a path."""
        if kind == "pak":
            folder = self.paks
            folder.mkdir(parents=True, exist_ok=True)
        elif kind == "lua" and self.lua.is_dir():
            folder = self.lua
        else:
            raise Problem("This folder comes with UE4SS. Press Install UE4SS first.")
        os.startfile(folder)
        return "Opened the mod folder."

    # ---- UE4SS

    def install_ue4ss(self, data=None):
        """Put the official release in ue4ss, without the dwmapi.dll that would load it at startup.

        Files already there are kept, so mods and settings survive."""
        if (self.ue4ss / "UE4SS.dll").is_file():
            raise Problem("UE4SS is already installed.")
        if data is None:
            data = download(UE4SS_URL)
        if hashlib.sha256(data).hexdigest() != UE4SS_SHA256:
            raise Problem("The download was damaged. Try again.")
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = [n for n in archive.namelist() if not n.endswith("/")]
        dll = next((n for n in names if n.split("/")[-1] == "UE4SS.dll"), None)
        if dll is None:
            raise Problem("The download was incomplete. Try again.")
        prefix = dll[: -len("UE4SS.dll")]
        files = {}
        for name in names:
            path = name[len(prefix):]
            if not name.startswith(prefix) or path.lower() == "dwmapi.dll":
                continue
            if any(p in ("", ".", "..") or ":" in p or "\\" in p for p in path.split("/")):
                raise Problem("The download was unsafe and was not installed.")
            files[path] = archive.read(name)
        # the setting the level changes were tested with
        ini = files.get("UE4SS-settings.ini")
        if ini:
            files["UE4SS-settings.ini"] = re.sub(rb"(?m)^(bUseUObjectArrayCache[ \t]*=[ \t]*)\w+", rb"\g<1>true", ini)
        # UE4SS.dll last: it is what marks the install as finished
        for path in sorted(files, key=lambda p: p == "UE4SS.dll"):
            target = self.ue4ss / path
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                put(target, files[path])
        return "UE4SS is installed. You can add Lua and DLL mods now."

    # ---- starting the game

    def sync(self):
        """Make the combined text and the list of maps match the paks that are turned on. Returns what to tell the player
        (empty if there is nothing to say). Called after every change and before the game starts."""
        found, notes = review(self), []
        try:
            if textmerge.apply(self.paks, found["text"]):
                notes.append("Text combined." if found["text"]["files"] else "Combined text removed.")
        except OSError as problem:
            notes.append(f"The combined text could not be saved ({problem}). Close the game and try again.")
        realms = self.lua / "CustomRealms"
        if realms.is_dir():
            try:
                if maplist.sync(realms, found["maps"]):
                    notes.append("Map list updated.")
            except OSError as problem:
                notes.append(f"The map list could not be saved ({problem}).")
        if (self.ue4ss / "UE4SS.dll").is_file() and self.lua.is_dir():
            try:
                if caution.install(self.lua, found["touched"], settings().get("caution", True)):
                    notes.append("Mission warnings updated.")
            except OSError as problem:
                notes.append(f"The mission warnings could not be saved ({problem}).")
        return " ".join(notes)

    def launch(self):
        if running():
            raise Problem("The game is already running.")
        self.sync()
        intro.restore(HOME)                          # a clip left from a game that did not end cleanly
        with_lua = any(m["on"] for m in self.lua_mods()) or (self.lua / caution.MOD / "enabled.txt").exists()
        note = ""
        if self.proxy.exists():
            off = self.proxy.with_name("dwmapi.dll.off")
            if off.exists():
                raise Problem("Delete dwmapi.dll from the game's Win64 folder. It crashes the game.")
            self.proxy.rename(off)
            note = " Turned off dwmapi.dll, which crashes the game."
        if with_lua:
            dll = self.ue4ss / "UE4SS.dll"
            if not dll.is_file():
                raise Problem("UE4SS.dll is missing, so Lua and DLL mods can't load. Reinstall UE4SS or turn those mods off.")
            # the .exe runs itself again as the loader; on its own, so closing the manager leaves it running
            loader = [sys.executable, "--load"] if FROZEN else [sys.executable, "-I", str(HERE / "late_load.py")]
            flag, seconds, extra = early_choice()
            arguments = [str(dll), f"{seconds:g}", *[f for f in FIXES if f != "--at-menu"], flag]
            note += extra
            clip = loading_clip() if settings().get("loading_clip", True) else None
            if clip:
                try:
                    said = intro.install(self.root, clip, HOME)
                except OSError as problem:
                    said = f"The loading clip was skipped ({problem})."
                if intro.installed(HOME):
                    arguments.append("--restore-intro")      # the loader takes it out again when the game closes
                note += " " + said if said else ""
            subprocess.Popen([*loader, *arguments], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        os.startfile(f"steam://rungameid/{STEAM_ID}")
        if with_lua:
            return ("Starting. " + ("" if flag != "--at-menu" else "Mods load on the main menu.")
                    + ("" if FROZEN else " Leave the new window open.") + note)
        return "Starting. No Lua or DLL mods are on." + note


def download(url):
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "DungeonsModManager"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            return reply.read(100 << 20)
    except OSError as error:
        raise Problem(f"The download failed: {error}")


def read_zip(stem, data):
    """Sort a zip into {pak name: bytes} and {Lua or DLL mod name: {path inside it: bytes}}."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = [i for i in archive.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")
                 and not i.filename.rsplit("/", 1)[-1].startswith("._")]      # a Mac's own extras
        if sum(i.file_size for i in names) > MAX_UPLOAD:
            raise Problem("That zip is too big (over 1 GB unpacked).")
        files = {}
        for info in names:
            parts = info.filename.replace("\\", "/").split("/")
            if any(p in ("", ".", "..") or ":" in p for p in parts):
                raise Problem("That zip is unsafe and was not installed.")
            files["/".join(parts)] = archive.read(info)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise Problem("That zip can't be opened.")
    paks, sources = {}, {}
    for path, content in files.items():
        if not path.lower().endswith(".pak"):
            continue
        name = path.split("/")[-1][:-4] + ".pak"
        sources.setdefault(name.lower(), []).append(path)      # Windows ignores case in file names
        paks[name] = content
    clashes = [" and ".join(found) for found in sources.values() if len(found) > 1]
    if clashes:
        raise Problem("That zip holds several versions of one mod: " + "; ".join(clashes)
                      + ". Unpack it and add the one you want.")
    lua, tops = {}, {}
    for path in files:
        parts = path.split("/")
        if len(parts) >= 2 and [p.lower() for p in parts[-2:]] in (["scripts", "main.lua"], ["dlls", "main.dll"]):
            top = parts[:-2]
            name = top[-1] if top else stem
            if name in BUILT_IN:
                raise Problem(f"That zip would replace part of UE4SS ({name}), so it was not installed.")
            prefix = "/".join(top) + "/" if top else ""
            if tops.setdefault(name.lower(), prefix) != prefix:
                raise Problem(f"That zip holds several versions of one mod: {tops[name.lower()]} and {prefix}. "
                              "Unpack it and add the one you want.")
            lua[name] = {p[len(prefix):]: c for p, c in files.items() if p.startswith(prefix)}
    return paks, lua


def running():
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {EXE}", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout     # no flashing console
    except OSError:
        return False
    return EXE.lower() in out.lower()


_reviews = {}


def review(game):
    """What the turned-on paks need: {"text": textmerge.plan, "maps": the Designer's maps among them}. Kept until a pak
    changes (or the key does), because reading them takes a moment and the page asks often."""
    on = [m["name"] for m in game.pak_mods() if m["on"]]
    key = settings().get("key", "")
    stamp = (str(game.root), hash(key), tuple((n, (game.paks / (n + ".pak")).stat().st_size,
                                                 (game.paks / (n + ".pak")).stat().st_mtime_ns) for n in on))
    if _reviews.get("stamp") != stamp:
        maps = []
        for name in on:
            maps += maplist.read(game.paks / (name + ".pak"))
        _reviews.update(stamp=stamp, found={"text": textmerge.plan(game.root, game.paks, on, HOME, key), "maps": maps,
                                            "touched": caution.scan(game.paks, on)})
    return _reviews["found"]


def state():
    root = find_game()
    if not root:
        return {"game": None, "browse": window is not None, "version": VERSION}
    game = Game(root)
    found = game.pak_mods()
    seen = review(game)
    text = seen["text"]
    if _reviews.get("applied") != _reviews["stamp"]:            # a mod was added or deleted by hand
        try:
            textmerge.apply(game.paks, text)
        except OSError:
            pass                                                # the game has it open: Launch does it
        _reviews["applied"] = _reviews["stamp"]
    return {"game": str(root), "version": VERSION, "paks": found, "lua": game.lua_mods(),
            "conflicts": paks.conflicts(game.paks, [m["name"] for m in found if m["on"]],
                                        handled={path.lower() for path in text["covered"]}),
            "text": {"merged": text["merged"], "clashes": text["clashes"][:40], "clash_count": len(text["clashes"]),
                     "problems": text["problems"], "key": text["key"], "saved_key": bool(settings().get("key"))},
            "caution": {"missions": [{"title": caution.TITLES[n], "mods": mods} for n, mods in sorted(seen["touched"].items())],
                        "on": bool(settings().get("caution", True))},
            "maps": {"listed": [m["name"] for m in seen["maps"]], "same_number": maplist.same_number(seen["maps"]),
                     "realms": (game.lua / "CustomRealms").is_dir()},
            "ue4ss": (game.ue4ss / "UE4SS.dll").is_file(), "running": running(),
            "early": bool(settings().get("early_load", EARLY_DEFAULT)),
            "clip": loading_clip() is not None, "show_clip": bool(settings().get("loading_clip", True))}


def act(path, query, body):
    """One button press. Returns the message to show."""
    if path in ("/game", "/browse"):
        chosen = pick_folder() if path == "/browse" else json.loads(body)["folder"].strip().strip('"')
        if chosen is None:
            return ""
        folder = game_folder(Path(chosen))
        if not folder:
            raise Problem("That is not the MinecraftDungeons folder.")
        save_settings(game=str(folder))
        return "Game folder saved."
    root = find_game()
    if not root:
        raise Problem("Choose the game folder first.")
    game = Game(root)
    if path == "/install":
        return (game.install(query["name"][0], body) + " " + game.sync()).strip()
    if path == "/ue4ss":
        if running():
            raise Problem("Close the game first.")
        return game.install_ue4ss()
    asked = json.loads(body)
    if path == "/open":
        return game.open_folder(asked.get("kind"))
    if path == "/toggle":
        (game.set_pak if asked["kind"] == "pak" else game.set_lua)(asked["name"], bool(asked["on"]))
        return (f"{asked['name']} {'on' if asked['on'] else 'off'}." + (" Restart the game to apply." if running() else "")
                + (" " + game.sync() if asked["kind"] == "pak" else ""))
    if path == "/delete":
        return (game.delete(asked["kind"], asked["name"], bool(asked["on"])) + " " + game.sync()).strip()
    if path == "/key":
        text = str(asked.get("key", "")).strip()
        if not text:
            save_settings(key="")
            return "Key removed."
        try:
            textmerge.gamepak.parse_key(text)
        except ValueError as problem:
            raise Problem(str(problem))
        save_settings(key=text)
        shown = review(game)["text"]["key"]
        if shown and shown[0] == "wrong":
            save_settings(key="")
            raise Problem(shown[1])
        return "Key saved. " + game.sync()
    if path == "/caution":
        save_settings(caution=bool(asked["on"]))
        return ("Mission warnings " + ("on. " if asked["on"] else "off. ") + game.sync()).strip()
    if path == "/clip":
        save_settings(loading_clip=bool(asked["on"]))
        return "The loading clip is " + ("on." if asked["on"] else "off.")
    if path == "/early":
        save_settings(early_load=bool(asked["on"]))
        return "Early loading " + ("on." if asked["on"] else "off.") + (" Restart the game to apply." if running() else "")
    if path == "/launch":
        return game.launch()
    raise Problem("Unknown action.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, kind, data):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def ours(self):
        return self.headers.get("Host", "").split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        path = urlparse(self.path).path
        if not self.ours():
            return self.send(403, "text/plain", b"no")
        if path == "/":
            return self.send(200, "text/html; charset=utf-8", (HERE / "web" / "index.html").read_bytes())
        if path == "/guide":
            return self.send(200, "text/html; charset=utf-8", guide.page(HERE / "web" / "guide.md").encode())
        if path == "/state":
            try:
                now = state()
            except FileNotFoundError:               # a file was renamed while we looked
                now = state()
            return self.send(200, "application/json", json.dumps(now).encode())
        self.send(404, "text/plain", b"not found")

    def do_POST(self):
        url = urlparse(self.path)
        # a header other websites cannot send here without permission we never give
        if not self.ours() or self.headers.get("X-Manager") != "1":
            return self.send(403, "text/plain", b"no")
        length = int(self.headers.get("Content-Length") or 0)
        try:
            if length > MAX_UPLOAD:
                raise Problem("That file is too big (over 1 GB).")
            body = self.rfile.read(length)
            if len(body) < length:
                return                                          # the page was closed while it was sending
            reply = {"ok": True, "message": act(url.path, parse_qs(url.query), body)}
        except Problem as problem:
            reply = {"ok": False, "message": str(problem)}
        except PermissionError:
            reply = {"ok": False, "message": "Windows blocked that. Close the game and try again. If it keeps happening, move the Manager to another folder."}
        except Exception as error:  # shown on the page rather than lost
            reply = {"ok": False, "message": f"{type(error).__name__}: {error}"}
        self.send(200, "application/json", json.dumps(reply).encode())


def has_webview2():
    """Whether the Edge engine that draws the window is here. Windows 11 and an updated Windows 10 have it."""
    import winreg
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, path in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"),
                       (winreg.HKEY_CURRENT_USER, "Software\\")):
        try:
            with winreg.OpenKey(hive, path + key) as found:
                if winreg.QueryValueEx(found, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def show_window(address):
    """The page in a window of its own, until it is closed. False if that cannot be done here."""
    global window
    try:
        if not has_webview2():
            return False
        import webview
        window = webview.create_window("Dungeons Mod Manager", address, width=820, height=900, min_size=(520, 420),
                              background_color="#17161c")
        webview.start(gui="edgechromium")
    except Exception as error:      # anything at all: the browser still works
        window = None
        print("no window:", error, flush=True)
        return False
    return True


def main():
    if sys.argv[1:2] != ["--load"] and not running():
        try:
            intro.restore(HOME)                      # a loading clip left behind by a game that crashed
        except Exception:
            pass
    if sys.argv[1:2] == ["--load"]:
        import late_load
        del sys.argv[1]
        return late_load.run()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)          # 0: any free one, so two copies never collide
    parser.add_argument("--browser", action="store_true", help="use the browser, not a window")
    parser.add_argument("--no-browser", action="store_true", help="only serve the page")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    address = f"http://127.0.0.1:{server.server_port}/"
    print("Dungeons Mod Manager:", address)
    if args.no_browser:
        return server.serve_forever()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if not args.browser and show_window(address):
        return                                                  # the window was closed: so is the manager
    webbrowser.open(address)
    # closing a browser tab does not stop a program, so leave something on screen that does
    ctypes.windll.user32.MessageBoxW(None, f"Dungeons Mod Manager is open in your browser:\n{address}\n\n"
                                     "Press OK to close it.", "Dungeons Mod Manager", 0x40)


if __name__ == "__main__":
    main()
