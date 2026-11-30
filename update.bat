@echo off
cd /d "%~dp0"
py fetch.py
py build.py
if not "%1"=="auto" start "" "web\index.html"
