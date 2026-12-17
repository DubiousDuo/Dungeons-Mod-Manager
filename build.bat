@echo off
rem Builds dist\DungeonsModManager.exe. Needs Python 3 and: python -m pip install pyinstaller
cd /d "%~dp0"
python -m PyInstaller --onefile --clean --noconfirm --name DungeonsModManager --add-data "web;web" manager.py || exit /b 1
copy /y LICENSE dist\LICENSE.txt >nul
for /f "delims=" %%p in ('python -c "import sys; print(sys.base_prefix)"') do copy /y "%%p\LICENSE.txt" "dist\Python LICENSE.txt" >nul
echo Built dist\DungeonsModManager.exe
