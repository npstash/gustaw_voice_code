@echo off
rem Remove the Voice Code tasks. See remove_tasks.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0remove_tasks.ps1"
