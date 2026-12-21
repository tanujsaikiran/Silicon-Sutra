@echo off
REM Used by Windows Task Scheduler. Generates scripts only for review.
cd /d "%~dp0"
call venv\Scripts\activate.bat
python main.py script >> log.txt 2>&1
