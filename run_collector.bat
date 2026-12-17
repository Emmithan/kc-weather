@echo off
rem Twice-daily run: soundings + models, outlook, alerts, dashboard. Used by Task Scheduler.
cd /d "%~dp0"
call "%USERPROFILE%\miniforge3\Scripts\activate.bat" wx
echo running > collector_running.flag
python sounding_collector.py --catchup 48 --models HRRR RAP RRFS GFS ECMWF --fxx 0 6 12 18 24 36 48 >> collector.log 2>&1
python outlook.py >> collector.log 2>&1
python simulate.py >> collector.log 2>&1
python alerts.py >> collector.log 2>&1
python make_charts.py >> collector.log 2>&1
python publish.py >> collector.log 2>&1
python notify_update.py --kind balloon --log collector.log >> collector.log 2>&1
del collector_running.flag 2>nul
