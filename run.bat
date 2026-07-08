@echo off
REM ========================================
REM  Meeting Agent — Foreground Execution
REM  Useful for debugging and testing
REM ========================================
echo Starting Meeting Agent (foreground) ...
echo Press Ctrl+C to stop.
echo.
python "%~dp0monitor.py"
pause
