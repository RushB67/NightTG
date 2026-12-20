@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Создаю виртуальное окружение .venv на Python 3.12...
    py -3.12 -m venv .venv
    if errorlevel 1 (
        echo Python 3.12 не найден, пробую стандартный python...
        python -m venv .venv
        if errorlevel 1 exit /b 1
    )
)

echo [2/5] Устанавливаю зависимости и PyInstaller...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements-build.txt
if errorlevel 1 exit /b 1

echo [3/5] Генерирую иконку NightTG...
".venv\Scripts\python.exe" make_icon.py
if errorlevel 1 exit /b 1

set "BACKUP_DIR=%TEMP%\NightTG_backup_%RANDOM%"
if exist "dist\NightTG" (
    mkdir "%BACKUP_DIR%" >nul 2>&1
    if exist "dist\NightTG\.env" copy /y "dist\NightTG\.env" "%BACKUP_DIR%\.env" >nul
    if exist "dist\NightTG\night_session.session" copy /y "dist\NightTG\night_session.session" "%BACKUP_DIR%\night_session.session" >nul
    if exist "dist\NightTG\night_session.session-journal" copy /y "dist\NightTG\night_session.session-journal" "%BACKUP_DIR%\night_session.session-journal" >nul
    if exist "dist\NightTG\night_log.jsonl" copy /y "dist\NightTG\night_log.jsonl" "%BACKUP_DIR%\night_log.jsonl" >nul
    if exist "dist\NightTG\custom_styles.json" copy /y "dist\NightTG\custom_styles.json" "%BACKUP_DIR%\custom_styles.json" >nul
)

echo [4/5] Собираю dist\NightTG\NightTG.exe...
".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name NightTG ^
    --icon night_tg.ico ^
    --add-data "night_tg.ico;." ^
    --add-data "night_tg_logo.png;." ^
    --collect-data customtkinter ^
    --collect-submodules telethon ^
    --collect-submodules google.genai ^
    --hidden-import pystray._win32 ^
    --hidden-import certifi ^
    --hidden-import requests ^
    gui_app.py
if errorlevel 1 exit /b 1

echo [5/5] Копирую README/.env.example, восстанавливаю пользовательские файлы и чищу build\...
copy /y ".env.example" "dist\NightTG\.env.example" >nul
copy /y "README.md" "dist\NightTG\README.md" >nul
if exist "%BACKUP_DIR%" (
    if exist "%BACKUP_DIR%\.env" copy /y "%BACKUP_DIR%\.env" "dist\NightTG\.env" >nul
    if exist "%BACKUP_DIR%\night_session.session" copy /y "%BACKUP_DIR%\night_session.session" "dist\NightTG\night_session.session" >nul
    if exist "%BACKUP_DIR%\night_session.session-journal" copy /y "%BACKUP_DIR%\night_session.session-journal" "dist\NightTG\night_session.session-journal" >nul
    if exist "%BACKUP_DIR%\night_log.jsonl" copy /y "%BACKUP_DIR%\night_log.jsonl" "dist\NightTG\night_log.jsonl" >nul
    if exist "%BACKUP_DIR%\custom_styles.json" copy /y "%BACKUP_DIR%\custom_styles.json" "dist\NightTG\custom_styles.json" >nul
    rmdir /s /q "%BACKUP_DIR%" >nul 2>&1
)
if exist "build" rmdir /s /q "build" >nul 2>&1

echo.
echo Готово! Запускайте: dist\NightTG\NightTG.exe
pause
