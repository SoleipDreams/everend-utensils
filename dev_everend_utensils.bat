@echo off
setlocal
set "APP_ROOT=%~dp0"
cd /d "%APP_ROOT%"
set "EVEREND_ROOT=%APP_ROOT%"

if not exist ".venv\Scripts\python.exe" (
    echo No se encontro el entorno virtual de Python.
    echo Ejecuta primero install_everend_utensils.bat.
    pause
    exit /b 1
)

echo Verificando el motor Python mediante el protocolo de Tauri...
".venv\Scripts\python.exe" -m src.bridge.doctor
if errorlevel 1 (
    echo.
    echo El motor Python no pudo responder con el catalogo completo.
    echo Revisa la instalacion de dependencias en .venv.
    pause
    exit /b 1
)

set "PACKAGE_MANAGER="
where pnpm >nul 2>nul
if not errorlevel 1 set "PACKAGE_MANAGER=pnpm"

if not defined PACKAGE_MANAGER (
    where corepack >nul 2>nul
    if not errorlevel 1 set "PACKAGE_MANAGER=corepack pnpm"
)

if not defined PACKAGE_MANAGER (
    where npm >nul 2>nul
    if not errorlevel 1 set "PACKAGE_MANAGER=npm exec --yes pnpm@11 --"
)

if not defined PACKAGE_MANAGER (
    echo No se encontro un gestor de paquetes Node.js.
    echo Instala Node.js desde https://nodejs.org/ y vuelve a ejecutar este BAT.
    pause
    exit /b 1
)

if not exist "node_modules\.bin\tauri.cmd" (
    echo Instalando el CLI de Tauri...
    call %PACKAGE_MANAGER% install
    if errorlevel 1 (
        echo.
        echo No se pudo instalar el CLI de Tauri.
        pause
        exit /b 1
    )
)

if not exist "frontend\node_modules\.bin\vite.cmd" if not exist "frontend\node_modules\@tauri-apps\plugin-dialog" (
    echo Instalando las dependencias del frontend...
    call %PACKAGE_MANAGER% --dir frontend install --ignore-scripts
    if errorlevel 1 (
        echo.
        echo No se pudieron instalar las dependencias del frontend.
        pause
        exit /b 1
    )
)

echo Ejecutando Everend Utensils con Tauri dev...
echo La interfaz web se levantara en http://127.0.0.1:1420 y Rust abrira la ventana nativa.
echo.
call %PACKAGE_MANAGER% tauri dev

if errorlevel 1 (
    echo.
    echo Tauri termino con un error.
    pause
)
exit /b 0
