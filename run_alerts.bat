@echo off
rem Hourly: check alerts (NWS warnings etc.) and refresh the dashboard. Skips while the big run is going.
cd /d "%~dp0"
if exist collector_running.flag exit /b 0
call "%USERPROFILE%\miniforge3\Scripts\activate.bat" wx
python alerts.py >> alerts.log 2>&1
python make_charts.py >> alerts.log 2>&1
python publish.py >> alerts.log 2>&1
python notify_update.py --kind hourly --log alerts.log >> alerts.log 2>&1
