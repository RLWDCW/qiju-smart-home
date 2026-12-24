@echo off
cd /d "%~dp0"
python -X utf8 -u scripts/local.py --benchmark
pause
