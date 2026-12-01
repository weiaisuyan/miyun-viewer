@echo off
rem Shell calls: backend.cmd <port> <data dir>
setlocal
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
rem 日志超过 10MB 先转存一份，避免 backend.log 无限长
if exist "%~dp0backend.log" for %%A in ("%~dp0backend.log") do if %%~zA GTR 10485760 move /y "%~dp0backend.log" "%~dp0backend.old.log" >nul
"%~dp0python\pythonw.exe" "%~dp0app.py" --headless --port %1 --data-dir %2 1>"%~dp0backend.log" 2>&1