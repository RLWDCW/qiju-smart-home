@echo off
cd /d "%~dp0"
python -X utf8 -u scripts/setup_laya.py
if errorlevel 1 goto failed
runtime\laya-env\Scripts\python.exe -X utf8 -u scripts/run_laya.py --benchmark
if errorlevel 1 goto failed
pause
exit /b 0
:failed
pause
exit /b 1
