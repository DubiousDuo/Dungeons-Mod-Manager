# Dungeons Mod Manager

Turn Minecraft Dungeons mods on and off, add new ones, and start the game with them.

For Windows and the Steam version of the game. Play offline.

*Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.*

## Start

1. Put `DungeonsModManager.exe` in a folder of its own and run it.
2. Drop a `.pak` or `.zip` mod on the window.
3. Press **Launch**.

For Lua and DLL mods, press **Install UE4SS** once.

## What it does

- Turns `.pak`, Lua and DLL mods on and off.
- Warns when mods clash, and says which one the game should use.
- Combines mods that change the game's text, so they work together.
- Marks the missions your mods change on the mission map.
- Manages your maps from [Dungeons Designer](https://github.com/DubiousDuo/DungeonsDesigner).

## Problem?

| What you see | What to do |
| --- | --- |
| The game crashes on start | Turn off **Load Lua mods early**, then turn your mods off one at a time. |
| Lua or DLL mods do nothing | Start the game with **Launch**, and wait for "Mods loaded" before you press Play. |
| Two mods change the same files | Nothing, unless something looks wrong. Then turn one of them off. |
| My antivirus complains | Loading mods into a running game can look like malware. The source is here to check. |

Everything else is in the [guide](web/guide.md), which is also in the app under **Guide**.

## Running from source

Install Python 3, then `python -m pip install pywebview`, and run `Mod Manager.bat`. `BUILDING.md` explains how to build the
`.exe`, which includes Python under the [PSF licence](https://docs.python.org/3/license.html).
