@echo off
cd /d "%~dp0"
title AgendaSaude 2.0
set "AGENDA_PORT=8000"
set "AGENDA_HOST=127.0.0.1"
where py >nul 2>nul
if errorlevel 1 (set "PYTHON=python") else (set "PYTHON=py -3")
%PYTHON% --version
if errorlevel 1 goto fim
%PYTHON% backend\demo_data.py
if errorlevel 1 goto fim
%PYTHON% backend\app.py --open-browser
:fim
pause
