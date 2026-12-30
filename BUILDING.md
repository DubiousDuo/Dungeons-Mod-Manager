# Building Dungeons Mod Manager

How to make `DungeonsModManager.exe` from this source, and what the program does, for anyone checking the download.

## Tools

- Windows 11, 64-bit
- [Python](https://www.python.org/downloads/) 3.13.15, 64-bit. Tick **Add python.exe to PATH** when installing
- [Git](https://git-scm.com/), or **Code > Download ZIP** on GitHub
- PyInstaller 6.22.3 and pywebview 6.2.1, with the versions below

## Build the .exe

In PowerShell:

```powershell
git clone https://github.com/DubiousDuo/Dungeons-Mod-Manager.git
cd Dungeons-Mod-Manager
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.11 pywebview==6.2.1 pythonnet==3.2.1 clr_loader==0.3.1 cffi==2.1.1 pycparser==3.12 bottle==0.13.5 proxy_tools==0.1.0 typing_extensions==4.16.0 altgraph==0.17.5 packaging==26.4 pefile==2024.8.26 pywin32-ctypes==0.2.3 setuptools==84.2.1
.\build.bat
```

If PowerShell will not run `Activate.ps1`, use a Command Prompt and `.venv\Scripts\activate.bat` instead.

The result is `dist\DungeonsModManager.exe`.

The program is the Python files in this folder, packed with `web\` and `lua\` into one file by PyInstaller. It has no DLL
or other compiled part of its own: the small pieces of machine code it writes into the game are spelled out, with what
each does, in `late_load.py`. (If you put a `loading_clip.mp4` next to `build.bat`, it is packed in too. The released file
has none.)

## Comparing with the released file

The released `DungeonsModManager.exe` has SHA-256:

`0BAD1C4F64B39F4D212B397F34A50B8C86BC7D3E57FE5F0CCF5EBCCD9F7C2281`

A build of your own will **not** have the same SHA-256: PyInstaller stores times in the file, and Git may change line
endings on checkout. To compare what is inside, unpack both with `pyi-archive_viewer` (it comes with PyInstaller).

Checked on 2026-12-29: a build from a clean copy of this source held the same parts as the released file, with the same
contents apart from build times. One part is only in the released file: `web\guide.md`, the text behind the **Guide** button.

## Why a scanner may flag it

- It is an unsigned, one-file PyInstaller program, which unpacks itself to a temporary folder when run. Some scanners
  flag that packaging whatever is inside.
- **It injects a DLL into the game.** When a Lua or DLL mod is on, `late_load.py` waits for
  `Dungeons-Win64-Shipping.exe` and loads `UE4SS.dll` into it (`OpenProcess`, `VirtualAllocEx`, `WriteProcessMemory`,
  `CreateRemoteThread` with `LoadLibraryW`). Loading it late avoids a crash this game has when UE4SS loads at startup.
- **It changes the running game's memory**, after checking that the bytes are what it expects, with the game paused for
  the change: two crash fixes, a block on the game shutting itself down except when you quit, and, only if a mod asks,
  enchantment rarity, price and top level. The game's files are not changed by this. It is all in `late_load.py`.
- While it waits to load, it checks one key, F8 ("load now"). It records no typing.
- To load, it starts itself a second time as a separate process (`--load`).

## What it does on your PC

- Serves its page on `127.0.0.1` only (this PC), and shows it in an Edge WebView2 window or your browser.
- One download, only when you press **Install UE4SS**: the official UE4SS 4.0.0 release from GitHub, checked against a
  fixed SHA-256 before it is used. It sends nothing about you or your PC.
- Reads the Windows registry to find Steam and WebView2.
- Writes to the game folder: your mods, UE4SS, its own small mods, combined text, and the list of custom maps. **Delete**
  sends a mod to the Recycle Bin. It renames a
  `dwmapi.dll` there to `dwmapi.dll.off`, because that file would crash the game.
- With a loading clip, swaps one of the game's splash videos and adds two lines to `Game.ini`, and puts both back.
- Reads your AES key only if two text mods are on; it is saved in `settings.json` beside the program.
- Starts the game through Steam.
