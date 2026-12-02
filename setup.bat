@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   qBit-AutoManager - environment setup
echo ============================================
echo.

set "PYTHON=python"

where %PYTHON% >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH.
    echo Install Python 3.10+ from https://www.python.org/downloads/
    echo and check "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

%PYTHON% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required. Current version:
    %PYTHON% --version
    echo.
    pause
    exit /b 1
)

if /i "%~1"=="--force" (
    if exist ".venv" (
        echo [1/4] Removing old .venv ...
        rmdir /s /q ".venv"
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment .venv ...
    %PYTHON% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv
        echo.
        pause
        exit /b 1
    )
) else (
    echo [1/4] .venv already exists, reusing it.
)

echo [2/4] Upgrading pip ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :pip_error

echo [3/4] Installing dependencies from requirements.txt ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :pip_error

echo [4/4] Checking .env ...
if exist ".env" (
    echo .env already exists, leaving it unchanged.
) else if exist ".env.example" (
    copy /y ".env.example" ".env" >nul
    echo Created .env from .env.example
    echo IMPORTANT: open .env and fill in QBIT_USER and QBIT_PASS.
) else (
    echo [WARNING] Neither .env nor .env.example found.
)

echo.
echo Done. Start the app with runscript.bat
echo.
pause
exit /b 0

:pip_error
echo.
echo [ERROR] Failed to install dependencies.
echo Check your internet connection and the output above.
echo.
pause
exit /b 1
