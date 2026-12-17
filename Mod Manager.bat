@echo off
title Dungeons Mod Manager
python -I "%~dp0manager.py"
if errorlevel 1 pause
