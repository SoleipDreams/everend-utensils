$ErrorActionPreference = "Stop"

$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PythonExecutable = Join-Path $RepositoryRoot ".venv\Scripts\python.exe"
$BuildRoot = Join-Path $RepositoryRoot "output\sidecar-build"
$WorkDirectory = Join-Path $BuildRoot "work"
$SpecDirectory = Join-Path $BuildRoot "spec"
# Carpeta que src-tauri\tauri.installer.conf.json copia como bridge\ en la aplicación.
$TargetBinary = Join-Path $BuildRoot "everend-bridge\everend-bridge.exe"

if (-not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) {
    throw "Create the project virtual environment before building the sidecar: $PythonExecutable"
}

New-Item -ItemType Directory -Force -Path $BuildRoot, $WorkDirectory, $SpecDirectory | Out-Null

& $PythonExecutable -m PyInstaller `
    --noconfirm `
    --onedir `
    --name "everend-bridge" `
    --distpath $BuildRoot `
    --workpath $WorkDirectory `
    --specpath $SpecDirectory `
    --hidden-import pyhanko.sign.signers.pdf_signer `
    --hidden-import pyhanko.sign.validation `
    --hidden-import pyhanko_certvalidator `
    --hidden-import mcp.server.stdio `
    --hidden-import mcp.server.lowlevel `
    --hidden-import mcp.server.streamable_http `
    --hidden-import uvicorn `
    --hidden-import whisper `
    --collect-all whisper `
    --hidden-import pydub `
    --hidden-import pyperclip `
    --hidden-import imageio_ffmpeg `
    --hidden-import yt_dlp `
    --collect-all yt_dlp `
    --collect-all mcp.server `
    --collect-all mcp_types `
    --collect-all uvicorn `
    --collect-all starlette `
    --collect-all sse_starlette `
    --collect-binaries imageio_ffmpeg `
    --collect-data imageio_ffmpeg `
    (Join-Path $PSScriptRoot "bridge_entry.py")

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller could not build everend-bridge."
}

if (-not (Test-Path -LiteralPath $TargetBinary -PathType Leaf)) {
    throw "PyInstaller did not produce $TargetBinary"
}
Write-Host "Tauri sidecar ready: $TargetBinary"
