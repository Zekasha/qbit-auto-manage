@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   qBit-AutoManager - environment setup
echo ============================================
echo.

set "PYTHON=python"
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "MSVC_PATH="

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

%PYTHON% -c "import sys; sys.exit(0 if sys.version_info < (3, 16) else 1)"
if errorlevel 1 (
    echo [ERROR] This Python version is too new for the pinned dependencies.
    %PYTHON% --version
    echo.
    echo         There are no prebuilt wheels for one of the packages yet,
    echo         so pip would try to compile it from source and fail with
    echo         "Microsoft Visual C++ 14.0 or greater is required".
    echo.
    echo         Install 64-bit Python 3.12, 3.13, 3.14 or 3.15
    echo         from python.org and run: setup.bat --force
    echo.
    pause
    exit /b 1
)

echo [1/6] Checking environment ...
%PYTHON% -c "import platform, struct; print('    Python:', platform.python_version(), platform.architecture()[0], str(struct.calcsize('P') * 8) + '-bit')"

%PYTHON% -c "import struct, sys; sys.exit(0 if struct.calcsize('P') == 8 else 1)"
if errorlevel 1 (
    echo [ERROR] 32-bit Python detected. Prebuilt wheels for some packages
    echo         are only available for 64-bit Python.
    echo         Install 64-bit Python 3.12 or 3.13 from python.org.
    echo.
    pause
    exit /b 1
)

if exist "%VSWHERE%" (
    for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2^>nul`) do set "MSVC_PATH=%%i"
)

if defined MSVC_PATH (
    echo     C++ Build Tools: found
    echo         %MSVC_PATH%
) else (
    echo     C++ Build Tools: not found - not required with prebuilt wheels
)

set "VC_RUNTIME=missing"
if exist "%SystemRoot%\System32\vcruntime140.dll" set "VC_RUNTIME=found"
if exist "%SystemRoot%\System32\vcruntime140_1.dll" set "VC_RUNTIME=found"
echo     VC++ runtime: %VC_RUNTIME%
if "%VC_RUNTIME%"=="missing" (
    echo     [WARNING] Microsoft Visual C++ Redistributable x64 may be missing.
    echo     If the app later fails with a DLL error, install it from:
    echo     https://aka.ms/vs/17/release/vc_redist.x64.exe
)
echo.

if /i "%~1"=="--force" (
    if exist ".venv" (
        echo [2/6] Removing old .venv ...
        rmdir /s /q ".venv"
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo [2/6] Creating virtual environment .venv ...
    %PYTHON% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv
        echo.
        pause
        exit /b 1
    )
) else (
    echo [2/6] .venv already exists, reusing it.
)

echo [3/6] Upgrading pip ...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check
if errorlevel 1 goto :pip_error

echo [4/6] Installing dependencies from prebuilt wheels ...
".venv\Scripts\python.exe" -m pip install --only-binary=:all: --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :wheel_error

:after_install
echo [5/6] Checking .env ...
if exist ".env" (
    echo .env already exists, leaving it unchanged.
) else if exist ".env.example" (
    copy /y ".env.example" ".env" >nul
    echo Created .env from .env.example
    echo IMPORTANT: open .env and fill in QBIT_USER and QBIT_PASS.
) else (
    echo [WARNING] Neither .env nor .env.example found.
)

echo [6/6] Creating qBit-AutoManager.lnk ...
powershell -NoProfile -ExecutionPolicy Bypass -File "create_shortcut.ps1"
if errorlevel 1 (
    echo [WARNING] Could not create the shortcut. You can still use runscript.bat.
)

echo.
echo Done. Start the app with qBit-AutoManager.lnk
echo For a console with logs use runscript.bat
echo.
pause
exit /b 0

:wheel_error
echo.
echo [ERROR] pip could not install the dependencies from prebuilt wheels.
echo         Either there is no wheel for this Python version, or the
echo         download failed (network problem), so pip tried to compile
echo         a package from source.
echo.
echo         Compiling requires "Microsoft Visual C++ 14.0 or greater"
echo         (Visual Studio Build Tools with the "Desktop development
echo         with C++" workload and the Windows SDK).
echo.
echo Detected environment:
".venv\Scripts\python.exe" -c "import platform, struct; print('    Python:', platform.python_version(), platform.architecture()[0], str(struct.calcsize('P') * 8) + '-bit')"
if defined MSVC_PATH (
    echo     C++ Build Tools: %MSVC_PATH%
    echo.
    echo Retrying installation with source builds. This can take a while ...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :pip_error
    echo.
    echo Source build succeeded.
    goto :after_install
)
echo     C++ Build Tools: not found
echo.
echo Fixes, in order of preference:
echo   1. If this Python is brand new, install 64-bit Python 3.12-3.15
echo      from python.org, then run: setup.bat --force
echo      These versions have prebuilt wheels for every dependency.
echo   2. Or install "Build Tools for Visual Studio":
echo      https://visualstudio.microsoft.com/visual-cpp-build-tools/
echo      Select "Desktop development with C++" and the Windows SDK,
echo      reopen the terminal, then run setup.bat again.
echo   3. Make sure the PC has internet access and try again.
echo.
echo The pip output above shows which package failed.
echo.
pause
exit /b 1

:pip_error
echo.
echo [ERROR] Failed to install dependencies.
echo Check your internet connection and the output above.
echo.
pause
exit /b 1
