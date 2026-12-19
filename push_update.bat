@echo off
rem Send code changes to GitHub so the cloud uses them right away (the push starts a site rebuild).
rem Usage:  push_update "what you changed"
rem Each push adds 1 to the app version; open copies of the site switch to the new version on their own.
cd /d "%~dp0"
if exist timberwolf_workflow.yml copy /y timberwolf_workflow.yml .github\workflows\timberwolf.yml >nul
if exist alerts_workflow.yml copy /y alerts_workflow.yml .github\workflows\timberwolf_alerts.yml >nul
set MSG=%~1
if "%MSG%"=="" set MSG=Update from PC
python bump_version.py "%MSG%" || echo (Couldn't bump the version number - is the wx environment active?)
git add -A
git commit -m "%MSG%"
git push
echo.
echo Done. GitHub is rebuilding the site now (Actions tab); it's live in about 2-3 minutes.
