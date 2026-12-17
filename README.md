# Dungeons Mod Manager

*Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.*

For the Steam version of Minecraft Dungeons, on Windows.

Put `DungeonsModManager.exe` in a folder of its own and run it: it keeps `settings.json` and `loader.log` beside
itself. It opens in its own window; closing that stops the manager. On a PC without Microsoft's WebView2 (some older
Windows 10 setups) it opens in your browser instead, with a small box that closes it.

To run it from the source instead, install Python 3, `python -m pip install pywebview`, and run `Mod Manager.bat`. `build.bat` builds the `.exe` with
PyInstaller (`python -m pip install pyinstaller pywebview`). The `.exe` includes Python, under the
[PSF licence](https://docs.python.org/3/license.html).

- Turns `.pak` mods (in `Paks\~mods`) and UE4SS Lua mods on and off.
- **Open Mod Folder** shows either kind's folder in Explorer.
- Adds mods from a `.pak` or `.zip`.
- Warns when two enabled `.pak` mods replace the same files, and says which the game should use.
- A Lua mod can make enchantments Powerful or common with a `rarity.txt` in its folder (`129 powerful`, one per line); `129 powerful +1` also adds a point to each level's price.
- A Lua mod can let enchantments be upgraded past level III with a `maxlevel.txt` in its folder holding the number (`5`). The game has numeral art only up to III.
  Applied on Launch, for this game version only.
- **Launch** starts the game through Steam. If any Lua mod is on, it then loads UE4SS once the main menu is up (F8 loads it
  by hand), because loading it at startup crashes this game, and patches the running game so that level changes survive. The files on disk are not
  changed by the patches.

A banner over the game says when the mods are still loading and when they are ready.

UE4SS is not included. **Install UE4SS** downloads the official 4.0.0 release from GitHub, checks it, and puts it in
`Dungeons\Binaries\Win64\ue4ss` without its `dwmapi.dll`.

The patches match one game build; they check before writing and skip if the code differs. Antivirus may flag an
injecting loader. Offline play only.
