@echo off
cd /d "%~dp0"
py paste.py
if errorlevel 1 goto end
py build.py
:end
pause
