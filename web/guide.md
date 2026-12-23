# Dungeons Mod Manager guide

You don't need this to use the Manager. It is for when you want to know more.

## Problem?

| What you see | What to do |
| --- | --- |
| The game crashes on start | Turn off **Load Lua mods early**, then turn your mods off one at a time. |
| Two mods change the same files | Nothing, unless something looks wrong. Then turn one of them off. |
| Lua or DLL mods do nothing | Start the game with **Launch**, and wait for "Mods loaded" before you press Play. |
| A map is missing in Custom Realms | Check that its .pak is on, then restart the game. |
| It asks for a key | Two of your mods change the game's text. See [Your game key](#your-game-key). |
| My antivirus complains | See [Antivirus](#antivirus). |

Still stuck? `loader.log` beside the Manager says what happened on the last launch. Send it along when you ask for help.

## Adding mods

Drop a `.pak` or `.zip` on the window. The Manager sorts it into the right folder and turns it on. A `.rar` or `.7z` has to
be unpacked first.

- `.pak` mods go in the game's `Paks\~mods` folder.
- Lua and DLL mods go in UE4SS's `Mods` folder. In a zip, that is a folder with `Scripts\main.lua` or `dlls\main.dll` in it.

A mod you turn off stays installed. To remove one for good, press **Open Mod Folder** and delete it.

## UE4SS

Lua and DLL mods need UE4SS, a separate program. **Install UE4SS** downloads the official 4.0.0 release from GitHub, checks
it, and puts it in `Dungeons\Binaries\Win64\ue4ss`. Its `dwmapi.dll` is left out, because it crashes this game.

## How Launch works

**Launch** starts the game through Steam. If a Lua or DLL mod is on, the Manager then loads UE4SS into the running game. It
waits for the main menu, because loading at the very start crashes the game. **F8** loads it by hand.

It also patches the running game so that changed levels keep working. The patches are made in memory only, for one version of
the game, and are skipped if the game's code is different. No game file is changed by them.

A banner over the game says when mods are loading and when they are ready.

## Load Lua mods early

Off by default. With it on, mods load a few seconds after the game starts, so they are ready before the Start button. On two
PCs that saved 7 to 15 seconds. Other PCs may behave differently: if the game crashes, turn it off. If the right moment isn't
seen within a minute, mods load on the main menu as usual.

For testing, a `load_delay.txt` beside the Manager overrides the switch: `names 0` (the same as the switch), `names 2` (two
seconds later), `level 0` (when the first level exists), or a plain number of seconds after the game starts.

## Loading clip

If there is a `loading_clip.mp4` beside the Manager, it plays instead of the Mojang splash while mods load.

- The game's own video is moved to `intro backup` beside the Manager, and comes back when the game closes. If the game or
  the Manager is cut off, it comes back the next time the Manager runs.
- Two lines are added to the game's `Game.ini` and taken out again. A copy from before the first change is kept as
  `Game.ini.before`.
- The clip should be H.264 Main, 1920x1080, 30 fps, with AAC stereo sound at 48 kHz. It ends when the game is ready, about
  21 seconds after its window appears.
- While the clip is in, the game's other startup logos don't play.

## Mods that change the same files

The game uses only one copy of each file. When two mods both change one, the other mod's version is ignored. The Manager
names the mod the game should use: a file name ending in `_P` goes first, then the one later in the alphabet.

Often this is harmless. If one of the mods doesn't work as it should, turn the other off. Files that are exactly the same in
both mods are not reported.

## Mods that change the game's text

All of the game's text is in one file, so normally only one text mod can work. The Manager compares each mod with the game's
own text and combines the changes into `zz_DMM_MergedText_9999_P.pak`. It adds, updates and removes that file by itself.

If two mods change the same line, only one can show. The Manager lists those lines and which mod is used. If a mod's text file
can't be read, nothing is combined, and the Manager names that mod and the one the game will use.

## Your game key

The game's own text file is locked. To combine text mods, the Manager needs the game's AES key, the same one Dungeons Designer
uses. It asks only when two text mods are on.

The key is saved in `settings.json` beside the Manager and never leaves your PC. Don't share that file. The game's text is
copied once into `game_text`, and again after a game update. Without a key everything else still works.

## Missions your mods change

A mission is listed when a mod holds its level file, or tiles, blocks, decorations or DLC mobs it uses. Only file names are
checked, so a mission can be listed for a change you will never notice.

**Mark them on the mission map** writes "Proceed with caution" and the mod's name on those diamonds. Nothing is blocked. It
uses a small Lua mod (`MissionCaution`), so UE4SS is loaded at launch while it is on.

## Maps from Dungeons Designer

Each map is one file, `zz_Designer_<map>.pak`. Turn it off, or delete it, and its diamond disappears from Custom Realms. Add
one from a friend and it appears.

The maps need the Custom Realms mod. Dungeons Designer installs it when you press **Build as its own map**. Two maps with the
same mission number can't be used together.

## Antivirus

Loading a mod into a running game looks the same to a scanner as what some malware does, so a warning is possible. The Manager's
source is on [GitHub](https://github.com/DubiousDuo/Dungeons-Mod-Manager), and `BUILDING.md` there explains how to build the
program yourself.

## Where things are kept

Everything is beside the Manager: `settings.json`, `loader.log` (the last launch) and `logs` (the last 30). The Manager opens
in its own window. On a PC without Microsoft's WebView2 it opens in your browser instead, with a small box that closes it.

## For mod makers

A Lua mod can come with these files. They are used by **Launch**, for this game version only.

- `rarity.txt` makes enchantments powerful or common, one per line: `129 powerful`. `129 powerful +1` also adds a point to the
  price of each level.
- `maxlevel.txt` holds one number, the highest level enchantments can be upgraded to. The game has numeral art up to III.
