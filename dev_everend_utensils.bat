@echo off
setlocal
set "APP_ROOT=%~dp0"
cd /d "%APP_ROOT%"

if not exist ".venv\Scripts\python.exe" (
    echo No se encontro el entorno virtual.
    echo Ejecuta primero install_everend_utensils.bat.
    pause
    exit /b 1
)

echo Ejecutando Everend Utensils desde el codigo fuente...
echo Cierra la ventana de la aplicacion y vuelve a ejecutar este BAT despues de modificar codigo.
echo.
call ".venv\Scripts\python.exe" "main.py"

if errorlevel 1 (
    echo.
    echo La aplicacion termino con un error.
    pause
)
exit /b 0
