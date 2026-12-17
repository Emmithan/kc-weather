@echo off
rem Serves the dashboard on your home Wi-Fi at http://<this laptop's IP>:8000/
rem The minimized window must stay open while you use it.
cd /d "%~dp0data"
call "%USERPROFILE%\miniforge3\Scripts\activate.bat" wx
start "Sounding dashboard server" /min python -m http.server 8000 --bind 0.0.0.0
