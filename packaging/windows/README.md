# Empaquetado Windows

## Requisitos

- Windows 10/11 x64.
- Python y el entorno virtual del proyecto.
- Visual Studio Build Tools con C++ para `pyside6-deploy`/Nuitka.
- Rust estable, Node.js y pnpm para la aplicación Tauri.
- PyInstaller instalado mediante `pip install -e ".[dev]"`.
- Inno Setup para generar el instalador EXE.
- Un `ffmpeg.exe` distribuible colocado en `resources/ffmpeg/ffmpeg.exe`.
- Las dependencias completas instaladas con `pip install -e ".[all]"`, incluyendo `yt-dlp`.

## Build

Desde la raíz del proyecto:

```powershell
.\.venv\Scripts\Activate.ps1
pyside6-deploy -c pysidedeploy.spec
iscc packaging\windows\EverendUtensils.iss
```

El icono del ejecutable se configura en `pysidedeploy.spec` y se genera desde
`resources/branding/everend-utensils.ico`. El instalador y los accesos directos
usan el icono embebido en `main.exe`.

El instalador no descarga Python, FFmpeg ni el modelo de Whisper. FFmpeg se incluye en el paquete; Whisper se descarga bajo demanda cuando el usuario inicia una transcripción.

## Build Tauri con sidecar incluido

```powershell
.\.venv\Scripts\Activate.ps1
.\packaging\windows\build_tauri_sidecar.ps1
pnpm install
pnpm --dir frontend install
pnpm tauri build --config src-tauri/tauri.installer.conf.json
```

El primer comando genera la carpeta `output/sidecar-build/everend-bridge/`. La configuración `tauri.installer.conf.json` la incluye como `bridge/`, ya descomprimida para que la aplicación abra rápido, junto con las licencias y avisos de terceros. `yt-dlp` se incorpora al sidecar porque está instalado en `.venv` durante el build; la aplicación instalada no necesita una instalación local de Python ni de `yt-dlp`.

El instalador queda en `src-tauri/target/release/bundle/nsis/`.

## Build portable

Para crear las dos versiones portables, con el ejecutable Tauri y el bridge autocontenido:

```powershell
.\packaging\windows\build_portable.ps1
```

El resultado queda separado en `output/portable/light/Everend Utensils/` y
`output/portable/full/Everend Utensils/`. También se generan ZIP independientes
en `output/`, por lo que la versión completa pesada se puede descargar solo cuando
se necesite.

Para generar solo una versión:

```powershell
.\packaging\windows\build_portable.ps1 -Variant Light
.\packaging\windows\build_portable.ps1 -Variant Full
```

Para copiar los binarios existentes sin recompilar la aplicación Tauri:

```powershell
.\packaging\windows\build_portable.ps1 -SkipBuild
```

La portable no requiere Python ni `yt-dlp` instalados. El bridge portable usa `onedir` para arrancar sin la espera de extracción de un ejecutable `onefile`. Windows puede requerir Microsoft Edge WebView2 Runtime.

La versión ligera conserva la descarga de videos, las operaciones PDF/imagen
básicas y el bridge de yt-dlp. La transcripción Whisper, FFmpeg, PDF a Word y sus
dependencias grandes quedan únicamente en la versión completa.

Si una computadora no tiene FFmpeg en `PATH`, puede añadirse sin descargar la
versión completa: usa `Everend-Utensils-0.1.0-portable-light-ffmpeg-addon-win-x64.zip`
y extrae su carpeta `Everend Utensils` encima de la carpeta de la versión ligera.
