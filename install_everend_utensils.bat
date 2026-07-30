@echo off
setlocal
set "APP_ROOT=%~dp0"
cd /d "%APP_ROOT%"

echo ============================================
echo   Everend Utensils - Instalacion local de desarrollo
echo ============================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON_CMD=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PYTHON_CMD=python"
    ) else (
        echo ERROR: No se encontro Python 3.
        echo Instala Python desde https://www.python.org/downloads/windows/
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo Creando entorno virtual...
    call %PYTHON_CMD% -m venv .venv
    if errorlevel 1 goto :error
)

echo Actualizando pip...
call ".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :error

echo Instalando dependencias del proyecto...
call ".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :error

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo.
    echo AVISO: FFmpeg no esta en el PATH.
    echo La transcripcion de audio requiere FFmpeg o resources\ffmpeg\ffmpeg.exe.
)

echo.
echo Instalacion lista.
echo Usa run_everend_utensils.bat para abrir la aplicacion.
pause
exit /b 0

:error
echo.
echo ERROR: No se pudo completar la instalacion.
pause
exit /b 1
