@echo off
cd /d "%~dp0"
git pull -q --ff-only
if errorlevel 1 echo SYNC FAILED - showing the data already on this computer
py build.py
if not "%1"=="auto" start "" "web\index.html"
