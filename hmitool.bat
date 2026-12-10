@echo off
rem hmitool - portable Windows launcher (works with .venv, PATH Python, or Python Launcher)
setlocal
set "HMITOOL_ROOT=%~dp0"
set "PYTHONPATH=%HMITOOL_ROOT%;%PYTHONPATH%"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

if defined HMITOOL_PYTHON (
    if exist "%HMITOOL_PYTHON%" (
        "%HMITOOL_PYTHON%" -m hmitool %*
        exit /b %ERRORLEVEL%
    )
)

if exist "%HMITOOL_ROOT%.venv\Scripts\python.exe" (
    "%HMITOOL_ROOT%.venv\Scripts\python.exe" -m hmitool %*
    exit /b %ERRORLEVEL%
)

for %%V in (313 312 311 310 39) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (
        "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" -m hmitool %*
        exit /b %ERRORLEVEL%
    )
)

where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 -m hmitool %*
    exit /b %ERRORLEVEL%
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
    python -m hmitool %*
    exit /b %ERRORLEVEL%
)

echo LOI: Khong tim thay Python 3.9+. Hay cai Python roi chay: scripts\install.ps1 1>&2
exit /b 1
