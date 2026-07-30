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

start "Everend Utensils" /d "%APP_ROOT%" ".venv\Scripts\pythonw.exe" "main.py"
exit /b 0
