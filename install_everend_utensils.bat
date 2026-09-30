@echo off
setlocal
set "APP_ROOT=%~dp0"
cd /d "%APP_ROOT%"

echo ============================================
echo   Everend Utensils - Instalacion local de desarrollo
echo ============================================
echo.

if not exist ".venv\Scripts\python.exe" goto :create_venv
goto :venv_ready

:create_venv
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

echo Creando entorno virtual...
call %PYTHON_CMD% -m venv .venv
if errorlevel 1 goto :error

:venv_ready
if not exist ".venv\Scripts\python.exe" (
    echo ERROR: No se pudo crear o localizar .venv.
    goto :error
)

rem PyTorch incluye rutas muy largas. Usamos una unidad temporal para evitar
rem WinError 206 cuando el repositorio está ubicado en una ruta profunda.
set "SHORT_DRIVE=Z:"
set "SHORT_DRIVE_MOUNTED=0"
if exist "%SHORT_DRIVE%\" (
    echo ERROR: La unidad temporal Z: ya está en uso.
    echo Libera Z: o cambia SHORT_DRIVE en este archivo e inténtalo de nuevo.
    goto :error
)
subst %SHORT_DRIVE% "%APP_ROOT%"
if errorlevel 1 goto :error
set "SHORT_DRIVE_MOUNTED=1"

echo Actualizando pip...
call "%SHORT_DRIVE%\.venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :error

echo Instalando el proyecto y sus dependencias completas...
call "%SHORT_DRIVE%\.venv\Scripts\python.exe" -m pip install -e ".[all]"
if errorlevel 1 goto :error

if not exist "%APP_ROOT%resources\ffmpeg\ffmpeg.exe" where ffmpeg >nul 2>nul
if errorlevel 1 if not exist "%APP_ROOT%resources\ffmpeg\ffmpeg.exe" (
    echo.
    echo ERROR: FFmpeg no esta disponible.
    echo Instálalo en el PATH o coloca resources\ffmpeg\ffmpeg.exe.
    goto :error
)

echo Verificando dependencias de audio y YouTube...
call "%SHORT_DRIVE%\.venv\Scripts\python.exe" -c "import whisper, pydub, pyperclip, yt_dlp"
if errorlevel 1 goto :error

subst %SHORT_DRIVE% /d

echo.
echo Instalacion lista.
echo Usa run_everend_utensils.bat para abrir la aplicacion.
pause
exit /b 0

:error
if "%SHORT_DRIVE_MOUNTED%"=="1" subst %SHORT_DRIVE% /d >nul 2>nul
echo.
echo ERROR: No se pudo completar la instalacion.
pause
exit /b 1
