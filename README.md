# Dungeons Mod Manager

*Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.*

For the Steam version of Minecraft Dungeons, on Windows.

Put `DungeonsModManager.exe` in a folder of its own and run it: it keeps `settings.json`, `loader.log` and a `logs` folder (the logs of the last 30 launches) beside
itself. It opens in its own window; closing that stops the manager. On a PC without Microsoft's WebView2 (some older
Windows 10 setups) it opens in your browser instead, with a small box that closes it.

To run it from the source instead, install Python 3, `python -m pip install pywebview`, and run `Mod Manager.bat`. `build.bat` builds the `.exe` with
PyInstaller (`python -m pip install pyinstaller pywebview`). The `.exe` includes Python, under the
[PSF licence](https://docs.python.org/3/license.html).

- Turns `.pak` mods (in `Paks\~mods`) and UE4SS Lua and DLL mods on and off.
- **Open Mod Folder** shows either kind's folder in Explorer.
- Adds mods from a `.pak` or `.zip`. In a zip, a folder with `Scripts\main.lua` or `dlls\main.dll` is a UE4SS mod.
- Warns when two enabled `.pak` mods replace the same files, and says which the game should use.
- **Combines mods that change the game's words.** The game reads one text file (`Game.locres`), so when two enabled mods each
  change words, only one survives. The manager compares each mod's text file with the game's own, puts all the changes into one
  extra pak (`zz_DMM_MergedText_9999_P.pak`, which it adds, updates and removes itself and does not list), and warns when two mods
  give the same word different text (the later one wins). The game's own text file is locked, so the manager asks for your game's
  AES key, the same one Dungeons Designer asks for, but only when two text mods are on, and says why. The key stays in
  `settings.json` beside the manager; the game's own text file is copied once into a `game_text` folder beside it and used until
  the game updates. Only the game's own text file layout (version 2) is read: a mod with another is left out of the merge and
  reported. Without a key, nothing is combined and the plain "same files" warning stays.
- **Warns about missions your mods change.** A mod counts if its pak holds a mission's level file, a file of a tile group or art
  pack the mission uses, decor of a DLC the mission places, or an enemy of the mission's own DLC. The manager lists those missions,
  and with UE4SS installed it adds a small Lua mod (`MissionCaution`) that writes "Proceed with caution" and the mod's name on
  each of those diamonds. Nothing is blocked. A tick box on the page turns the in-game warning off; with it on, UE4SS is loaded at
  launch even if no other Lua mod is on. Only the list of files in each pak is read, so a file a mod adds counts the same as one
  it changes. Not yet tried in the game.
- **Lists the maps made in Dungeons Designer.** Each such map is a pak of its own (`zz_Designer_<map>.pak`) with a small file inside
  naming it. With the Custom Realms mod installed (the Designer does that), the manager keeps Custom Realms' list of maps
  (`maps.txt`, and the words in `texts.txt`) the same as the map paks that are on: turn one off, or remove it, and its diamond
  goes; add one from a friend and it appears. Lines for other maps in that list are left alone, and two maps with the same mission
  number are reported. Tried so far on test files only, not in the game.
- A Lua mod can make enchantments Powerful or common with a `rarity.txt` in its folder (`129 powerful`, one per line); `129 powerful +1` also adds a point to each level's price.
- A Lua mod can let enchantments be upgraded past level III with a `maxlevel.txt` in its folder holding the number (`5`). The game has numeral art only up to III.
  Applied on Launch, for this game version only.
- **Launch** starts the game through Steam. If any Lua or DLL mod is on, it then loads UE4SS once the main menu is up (F8 loads it
  by hand), because loading it at startup crashes this game, and patches the running game so that level changes survive. The files on disk are not
  changed by the patches.
- **Loading clip.** If a `loading_clip.mp4` is beside the manager (or built into it), a launch with Lua mods on plays it in place of the
  game's Mojang splash, so players see a message while the mods load. Before the launch the manager moves the game's
  `mojang_splash1080.mp4` into an `intro backup` folder beside the manager, puts the clip under that name, and adds two lines to the
  bottom of `[/Script/MoviePlayer.MoviePlayerSettings]` in `%LOCALAPPDATA%\Dungeons\Saved\Config\WindowsNoEditor\Game.ini`
  (`!StartupMovies=ClearArray` and `+StartupMovies=mojang_splash1080`); the rest of that file is left alone, and a copy of it from before
  the first change is kept as `Game.ini.before`. When the game closes, the loader takes out only those lines and puts the original movie
  back; if the game was changed by an update in the meantime, the new file is left as it is. A crash leaves a record, and the next time
  the manager starts or launches it finishes the job. Launches without Lua or DLL mods change nothing. A switch on the page turns it off.
  The clip should be H.264 Main, 1920x1080, 30 fps, with AAC stereo at 48 kHz, like the game's own splash files. While it is in, the
  game's other startup logos (Mojang, Unreal Engine, DoubleEleven) do not play unless the clip shows them. It is cut off when the
  game is ready, which was about 21 to 22 seconds after the game's window appeared on the two PCs tried.
- **Load Lua mods early (experimental)**, a switch under Launch, off by default. With it on, UE4SS goes in as soon as the game's
  engine has started, a few seconds after launch, so the mods are ready before the Start button instead of 7 to 15 seconds after it
  (measured on two PCs). If the engine's start is not seen within a minute, it loads on the main menu as before. It was tried on a
  fast PC and a slow laptop; other PCs and mods may behave differently. Loading earlier than this crashed the game on the fast PC.
  For testing, a `load_delay.txt` beside the manager overrides the switch: `names 0` (the same as the switch), `names 2` (two seconds
  later), `level 0` (when the first level exists) or a bare number of seconds after the game starts. A file the manager cannot read
  is reported when you press Launch.

A banner over the game says when the mods are still loading and when they are ready.

UE4SS is not included. **Install UE4SS** downloads the official 4.0.0 release from GitHub, checks it, and puts it in
`Dungeons\Binaries\Win64\ue4ss` without its `dwmapi.dll`.

The patches match one game build; they check before writing and skip if the code differs. Antivirus may flag an
injecting loader. Offline play only.
