@echo off
:: Relaunch with Administrator privileges so Remote Mouse can also control elevated apps (Task Manager, UAC, Admin terminals)
net session >nul 2>&1
if %errorLevel% neq 0 (
    powershell -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
call "%~dp0Start Remote Mouse.bat"
