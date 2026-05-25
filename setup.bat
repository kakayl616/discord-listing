@echo off
setlocal enabledelayedexpansion
title Discord Scraper - Setup
color 0A

echo.
echo  ============================================
echo   Discord Member Scraper - First Time Setup
echo  ============================================
echo.

:: Check if Python is installed
echo [1/4] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo  ERROR: Python is not installed or not in PATH.
    echo.
    echo  Please do the following:
    echo    1. Go to https://www.python.org/downloads/
    echo    2. Download and run the installer
    echo    3. On the FIRST screen, check "Add Python to PATH"
    echo    4. Then run this setup.bat again
    echo.
    pause
    exit /b 1
)
python --version
echo  Python found. OK.
echo.

:: Install pip packages
echo [2/4] Installing required packages...
echo  Running: pip install playwright python-dateutil
echo.
pip install playwright python-dateutil
if errorlevel 1 (
    echo.
    echo  ERROR: pip install failed. Make sure you have internet access.
    pause
    exit /b 1
)
echo.
echo  Packages installed. OK.
echo.

:: Install Playwright browsers
echo [3/4] Installing Playwright browser (Chromium)...
echo  This may take a minute - downloading browser files...
echo.
playwright install chromium
if errorlevel 1 (
    echo.
    echo  ERROR: Playwright browser install failed.
    echo  Try running this manually: playwright install chromium
    pause
    exit /b 1
)
echo.
echo  Browser installed. OK.
echo.

:: Done
echo [4/4] Setup complete!
echo.
echo  ============================================
echo   Everything is ready. To run the scraper:
echo.
echo     python scraper.py
echo.
echo   Or just double-click run.bat
echo  ============================================
echo.

:: Create run.bat for convenience
echo @echo off > run.bat
echo title Discord Scraper >> run.bat
echo cd /d "%~dp0" >> run.bat
echo python scraper.py >> run.bat
echo pause >> run.bat

echo  run.bat created next to this file.
echo.
pause
