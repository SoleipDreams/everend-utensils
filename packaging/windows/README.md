# Empaquetado Windows

## Requisitos

- Windows 10/11 x64.
- Python y el entorno virtual del proyecto.
- Visual Studio Build Tools con C++ para `pyside6-deploy`/Nuitka.
- Rust estable, Node.js y pnpm para la aplicación Tauri.
- PyInstaller instalado mediante `pip install -e ".[dev]"`.
- Inno Setup para generar el instalador EXE.
- Un `ffmpeg.exe` distribuible colocado en `resources/ffmpeg/ffmpeg.exe`.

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
pnpm tauri build
```

El primer comando genera `src-tauri/binaries/everend-bridge-x86_64-pc-windows-msvc.exe`. Tauri lo incluye como `externalBin`, junto con las licencias y avisos de terceros. La aplicación instalada usa este sidecar persistente y no necesita una instalación local de Python.
