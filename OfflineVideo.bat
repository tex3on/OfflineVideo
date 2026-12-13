@echo off
setlocal
set "APP_DIR=%~dp0"
set "PYTHONPATH=%APP_DIR%src;%PYTHONPATH%"

if exist "%APP_DIR%.venv\Scripts\pythonw.exe" (
    start "" /d "%APP_DIR%" "%APP_DIR%.venv\Scripts\pythonw.exe" "%APP_DIR%OfflineVideo.pyw" %*
    exit /b 0
)

if exist "%APP_DIR%.venv\Scripts\python.exe" (
    start "" /d "%APP_DIR%" "%APP_DIR%.venv\Scripts\python.exe" -m offline_video %*
    exit /b 0
)

where pythonw >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" /d "%APP_DIR%" pythonw "%APP_DIR%OfflineVideo.pyw" %*
    exit /b 0
)

start "" /d "%APP_DIR%" python -m offline_video %*
exit /b 0
