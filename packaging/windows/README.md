# Empaquetado Windows

## Requisitos

- Windows 10/11 x64.
- Python y el entorno virtual del proyecto.
- Visual Studio Build Tools con C++ para `pyside6-deploy`/Nuitka.
- Inno Setup para generar el instalador EXE.
- Un `ffmpeg.exe` distribuible colocado en `resources/ffmpeg/ffmpeg.exe`.

## Build

Desde la raíz del proyecto:

```powershell
.\.venv\Scripts\Activate.ps1
pyside6-deploy -c pysidedeploy.spec
iscc packaging\windows\EverendUtensils.iss
```

El instalador no descarga Python, FFmpeg ni el modelo de Whisper. FFmpeg se incluye en el paquete; Whisper se descarga bajo demanda cuando el usuario inicia una transcripción.
