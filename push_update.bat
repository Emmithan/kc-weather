@echo off
rem Send code changes to GitHub so the cloud uses them on its next run.
rem Usage:  push_update "what you changed"
cd /d "%~dp0"
if exist timberwolf_workflow.yml copy /y timberwolf_workflow.yml .github\workflows\timberwolf.yml >nul
git add -A
set MSG=%~1
if "%MSG%"=="" set MSG=Update from PC
git commit -m "%MSG%"
git push
echo.
echo Done. GitHub will use this code on the next run (or run it now: Actions ^> Timberwolf Wx ^> Run workflow).
