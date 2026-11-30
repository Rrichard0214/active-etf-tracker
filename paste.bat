@echo off
cd /d "%~dp0"
git pull -q --ff-only
py paste.py
if errorlevel 1 goto end
py build.py
git add data/snapshots/00406A
git diff --cached --quiet -- data/snapshots/00406A || git commit -q -m "Import 00406A" -- data/snapshots/00406A
git pull -q --rebase
git push -q
if errorlevel 1 echo UPLOAD FAILED - run paste.bat again later
:end
pause
