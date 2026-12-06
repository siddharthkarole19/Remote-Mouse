@echo off
setlocal
cd /d "%~dp0"

:: Prefer local .venv if present
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m server.main
    if errorlevel 1 pause
    exit /b
)

:: Check system Python
where python >nul 2>&1
if errorlevel 1 (
    echo [Remote Mouse] Python 3.10+ is required but was not found on PATH.
    echo Please install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

:: If dependencies are already installed globally, run directly
python -c "import fastapi, uvicorn, websockets, tkinter" >nul 2>&1
if %errorlevel% equ 0 (
    python -m server.main
    if errorlevel 1 pause
    exit /b
)

:: First-time auto-setup in local .venv
echo [Remote Mouse] First-time setup: creating virtual environment and installing dependencies...
python -m venv .venv
if errorlevel 1 (
    echo Failed to create virtual environment.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Failed to install dependencies from requirements.txt.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m server.main
if errorlevel 1 pause
