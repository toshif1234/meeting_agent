@echo off
REM ========================================
REM  Meeting Agent — Background Execution
REM  Runs silently without a console window
REM ========================================
echo Starting Meeting Agent in background ...
start /B "" pythonw "%~dp0monitor.py"
echo Meeting Agent is running in the background.
echo.
echo To stop it, use Task Manager or run:
echo   taskkill /IM pythonw.exe /F
echo.
echo Logs: %~dp0logs\meeting_agent.log
