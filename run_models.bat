@echo off
rem Fresh-models refresh (1:30 AM / PM): newest model runs for the outlook + simulation, then dashboard.
cd /d "%~dp0"
if exist collector_running.flag exit /b 0
call "%USERPROFILE%\miniforge3\Scripts\activate.bat" wx
echo running > collector_running.flag
python outlook.py >> models.log 2>&1
python simulate.py >> models.log 2>&1
python alerts.py >> models.log 2>&1
python make_charts.py >> models.log 2>&1
python publish.py >> models.log 2>&1
python notify_update.py --kind models --log models.log >> models.log 2>&1
del collector_running.flag 2>nul
