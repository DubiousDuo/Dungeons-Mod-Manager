@echo off
rem Builds dist\DungeonsModManager.exe. Needs Python 3 and: python -m pip install pyinstaller pywebview
cd /d "%~dp0"
rem a loading_clip.mp4 in this folder is built into the .exe (see intro.py)
if exist loading_clip.mp4 (
  python -m PyInstaller --onefile --noconsole --clean --noconfirm --name DungeonsModManager --add-data "web;web" --add-data "lua;lua" --add-data "loading_clip.mp4;." manager.py || exit /b 1
) else (
  python -m PyInstaller --onefile --noconsole --clean --noconfirm --name DungeonsModManager --add-data "web;web" --add-data "lua;lua" manager.py || exit /b 1
)
copy /y LICENSE dist\LICENSE.txt >nul
for /f "delims=" %%p in ('python -c "import sys; print(sys.base_prefix)"') do copy /y "%%p\LICENSE.txt" "dist\Python LICENSE.txt" >nul
python licences.py
echo Built dist\DungeonsModManager.exe
