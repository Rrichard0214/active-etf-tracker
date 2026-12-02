@echo off
cd /d "%~dp0"
git pull -q --ff-only
if "%~1"=="" (py paste.py --watch) else (py paste.py %*)
rem 2 = nothing new this time, but an earlier import may still be waiting for upload
if errorlevel 2 goto upload
if errorlevel 1 goto end
:upload
py build.py
git add data/snapshots/00406A
git diff --cached --quiet -- data/snapshots/00406A || git commit -q -m "Import 00406A" -- data/snapshots/00406A
git pull -q --rebase
git push -q
if errorlevel 1 (echo UPLOAD FAILED - run paste.bat again later) else (echo UPLOAD OK)
:end
pause
