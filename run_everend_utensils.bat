@echo off
setlocal
set "APP_ROOT=%~dp0"
cd /d "%APP_ROOT%"

if not exist ".venv\Scripts\pythonw.exe" (
    echo No se encontro el entorno virtual.
    echo Ejecuta primero install_everend_utensils.bat.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -c "import whisper, pydub, pyperclip" >nul 2>nul
if errorlevel 1 (
    echo Faltan dependencias de audio en .venv.
    echo Ejecuta install_everend_utensils.bat y vuelve a intentarlo.
    pause
    exit /b 1
)

if not exist "%APP_ROOT%resources\ffmpeg\ffmpeg.exe" where ffmpeg >nul 2>nul
if errorlevel 1 if not exist "%APP_ROOT%resources\ffmpeg\ffmpeg.exe" (
    echo No se encontro FFmpeg.
    echo Instálalo en el PATH o coloca resources\ffmpeg\ffmpeg.exe.
    pause
    exit /b 1
)

start "Everend Utensils" /d "%APP_ROOT%" ".venv\Scripts\pythonw.exe" "main.py"
exit /b 0
