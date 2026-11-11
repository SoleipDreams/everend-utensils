param(
    [ValidateSet("Light", "Full", "Both")]
    [string]$Variant = "Both",
    [switch]$SkipBuild,
    [switch]$SkipArchive
)

$ErrorActionPreference = "Stop"

$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PythonExecutable = Join-Path $RepositoryRoot ".venv\Scripts\python.exe"
$TauriExecutable = Join-Path $RepositoryRoot "src-tauri\target\release\everend-utensils.exe"
$PortableRootBase = Join-Path $RepositoryRoot "output\portable"
$PortableBridgeBuildRoot = Join-Path $RepositoryRoot "output\portable-bridge-build"
$PortableAddonRoot = Join-Path $RepositoryRoot "output\portable-addons"

if (-not $SkipBuild) {
    & (Join-Path $RepositoryRoot "packaging\windows\build_tauri_sidecar.ps1")
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo construir el sidecar Python."
    }

    Push-Location $RepositoryRoot
    try {
        & pnpm tauri build
        if ($LASTEXITCODE -ne 0) {
            throw "No se pudo construir la aplicación Tauri."
        }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) {
    throw "No se encontró el Python del entorno virtual: $PythonExecutable"
}

if (-not (Test-Path -LiteralPath $TauriExecutable -PathType Leaf)) {
    throw "Falta el ejecutable Tauri: $TauriExecutable"
}

function New-PortableVariant {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Id,
        [Parameter(Mandatory = $true)]
        [string]$Label,
        [Parameter(Mandatory = $true)]
        [bool]$Light
    )

    $bridgeBuildRoot = Join-Path $PortableBridgeBuildRoot $Id
    $bridgeDirectory = Join-Path $bridgeBuildRoot "everend-bridge"
    $portableRoot = Join-Path (Join-Path $PortableRootBase $Id) "Everend Utensils"
    $bridgeDestination = Join-Path $portableRoot "bridge"
    $archivePath = Join-Path $RepositoryRoot "output\Everend-Utensils-0.1.0-portable-$Id-win-x64.zip"

    if (Test-Path -LiteralPath $portableRoot) {
        Remove-Item -LiteralPath $portableRoot -Recurse -Force
    }
    if (Test-Path -LiteralPath $bridgeBuildRoot) {
        Remove-Item -LiteralPath $bridgeBuildRoot -Recurse -Force
    }

    New-Item -ItemType Directory -Force -Path $portableRoot | Out-Null
    New-Item -ItemType Directory -Force -Path $bridgeBuildRoot | Out-Null

    $pyInstallerArguments = @(
        "-m", "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--name", "everend-bridge",
        "--distpath", $bridgeBuildRoot,
        "--workpath", (Join-Path $bridgeBuildRoot "work"),
        "--specpath", (Join-Path $bridgeBuildRoot "spec"),
        "--hidden-import", "pyhanko.sign.signers.pdf_signer",
        "--hidden-import", "pyhanko.sign.validation",
        "--hidden-import", "pyhanko_certvalidator",
        "--hidden-import", "mcp.server.stdio",
        "--hidden-import", "mcp.server.lowlevel",
        "--hidden-import", "mcp.server.streamable_http",
        "--hidden-import", "uvicorn",
        "--hidden-import", "yt_dlp",
        "--collect-all", "mcp.server",
        "--collect-all", "mcp_types",
        "--collect-all", "uvicorn",
        "--collect-all", "starlette",
        "--collect-all", "sse_starlette",
        "--collect-all", "yt_dlp"
    )

    if ($Light) {
        # El perfil ligero conserva PDF, imágenes básicas y yt-dlp, pero deja
        # audio/IA, Qt y FFmpeg como componentes opcionales fuera del paquete.
        $pyInstallerArguments += @(
            "--exclude-module", "whisper",
            "--exclude-module", "torch",
            "--exclude-module", "torchaudio",
            "--exclude-module", "torchvision",
            "--exclude-module", "numba",
            "--exclude-module", "llvmlite",
            "--exclude-module", "imageio_ffmpeg",
            "--exclude-module", "pydub",
            "--exclude-module", "pyperclip",
            "--exclude-module", "pdf2docx",
            "--exclude-module", "cv2",
            "--exclude-module", "numpy",
            "--exclude-module", "PySide6",
            "--exclude-module", "shiboken6"
        )
    } else {
        $pyInstallerArguments += @(
            "--hidden-import", "whisper",
            "--collect-all", "whisper",
            "--hidden-import", "pydub",
            "--hidden-import", "pyperclip",
            "--hidden-import", "imageio_ffmpeg",
            "--collect-binaries", "imageio_ffmpeg",
            "--collect-data", "imageio_ffmpeg"
        )
    }

    $pyInstallerArguments += (Join-Path $RepositoryRoot "packaging\windows\bridge_entry.py")

    Write-Host "Construyendo bridge portable ($Label)..."
    & $PythonExecutable @pyInstallerArguments
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $bridgeDirectory "everend-bridge.exe") -PathType Leaf)) {
        throw "No se pudo construir el bridge portable ($Label)."
    }

    Copy-Item -LiteralPath $TauriExecutable -Destination (Join-Path $portableRoot "Everend Utensils.exe")
    New-Item -ItemType Directory -Force -Path $bridgeDestination | Out-Null
    Copy-Item -Path (Join-Path $bridgeDirectory "*") -Destination $bridgeDestination -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $RepositoryRoot "LICENSE") -Destination $portableRoot
    Copy-Item -LiteralPath (Join-Path $RepositoryRoot "LICENSE.MIT") -Destination $portableRoot
    Copy-Item -LiteralPath (Join-Path $RepositoryRoot "THIRD_PARTY_NOTICES.md") -Destination $portableRoot

    if ($Light) {
        $audioNote = "La transcripción de audio/Whisper no está incluida; usa la versión full si la necesitas."
        $ffmpegNote = "FFmpeg no está incluido; yt-dlp usará streams combinados o un ffmpeg disponible en PATH."
        $documentNote = "La conversión PDF a Word no está incluida en este perfil ligero; usa la versión full si la necesitas."
    } else {
        $audioNote = "Incluye las dependencias de transcripción de audio; el modelo Whisper se descarga bajo demanda."
        $ffmpegNote = "Incluye FFmpeg para combinar streams de video y audio."
        $documentNote = "Incluye la conversión PDF a Word."
    }

    $readme = @"
Everend Utensils portable ($Label)

Ejecuta: Everend Utensils.exe

Esta carpeta incluye el motor Python y yt-dlp en bridge/. No requiere Python instalado.
$audioNote
$ffmpegNote
$documentNote
Windows puede requerir Microsoft Edge WebView2 Runtime para mostrar la interfaz.
Los resultados se guardan en la carpeta de salida configurada por la aplicación.
Consulta THIRD_PARTY_NOTICES.md para las licencias de dependencias incluidas.
"@
    Set-Content -LiteralPath (Join-Path $portableRoot "README.txt") -Value $readme -Encoding UTF8

    $files = Get-ChildItem -LiteralPath $portableRoot -Recurse -File
    $totalBytes = ($files | Measure-Object -Property Length -Sum).Sum
    Write-Host ("Portable {0} creada: {1}" -f $Label, $portableRoot)
    Write-Host ("Tamaño total: {0:N2} MB" -f ($totalBytes / 1MB))

    if (-not $SkipArchive) {
        $archiveParent = Split-Path -Parent $archivePath
        New-Item -ItemType Directory -Force -Path $archiveParent | Out-Null
        if (Test-Path -LiteralPath $archivePath) {
            Remove-Item -LiteralPath $archivePath -Force
        }
        Compress-Archive -LiteralPath (Join-Path (Split-Path -Parent $portableRoot) "Everend Utensils") -DestinationPath $archivePath -CompressionLevel Optimal
        $archiveSize = (Get-Item -LiteralPath $archivePath).Length
        Write-Host ("ZIP opcional: {0} ({1:N2} MB)" -f $archivePath, ($archiveSize / 1MB))
    }
}

function New-OptionalFfmpegAddon {
    $sourceDirectory = Join-Path $RepositoryRoot ".venv\Lib\site-packages\imageio_ffmpeg\binaries"
    $source = Get-ChildItem -LiteralPath $sourceDirectory -Filter "ffmpeg*.exe" -File -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        Select-Object -First 1
    if (-not $source) {
        Write-Warning "No se encontró FFmpeg en imageio-ffmpeg; no se generará el complemento opcional."
        return
    }

    $addonRoot = Join-Path $PortableAddonRoot "light-ffmpeg"
    $addonPortableRoot = Join-Path $addonRoot "Everend Utensils"
    $addonFfmpegDirectory = Join-Path $addonPortableRoot "bridge\optional\ffmpeg"
    $archivePath = Join-Path $RepositoryRoot "output\Everend-Utensils-0.1.0-portable-light-ffmpeg-addon-win-x64.zip"

    if (Test-Path -LiteralPath $addonRoot) {
        Remove-Item -LiteralPath $addonRoot -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $addonFfmpegDirectory | Out-Null
    Copy-Item -LiteralPath $source.FullName -Destination (Join-Path $addonFfmpegDirectory "ffmpeg.exe")
    Set-Content -LiteralPath (Join-Path $addonPortableRoot "README.txt") -Value @"
Complemento FFmpeg para Everend Utensils portable ligera

Extrae la carpeta "Everend Utensils" de este ZIP encima de la carpeta
"Everend Utensils" de la versión ligera y reemplaza/combina los archivos.
Después, vuelve a ejecutar la aplicación. No requiere instalar FFmpeg en Windows.
"@ -Encoding UTF8

    if (-not $SkipArchive) {
        $archiveParent = Split-Path -Parent $archivePath
        New-Item -ItemType Directory -Force -Path $archiveParent | Out-Null
        if (Test-Path -LiteralPath $archivePath) {
            Remove-Item -LiteralPath $archivePath -Force
        }
        Compress-Archive -LiteralPath $addonPortableRoot -DestinationPath $archivePath -CompressionLevel Optimal
        $archiveSize = (Get-Item -LiteralPath $archivePath).Length
        Write-Host ("ZIP opcional de FFmpeg: {0} ({1:N2} MB)" -f $archivePath, ($archiveSize / 1MB))
    }
}

$buildLight = $Variant -in @("Light", "Both")
$buildFull = $Variant -in @("Full", "Both")

if ($buildLight) {
    New-PortableVariant -Id "light" -Label "ligera" -Light $true
    New-OptionalFfmpegAddon
}
if ($buildFull) {
    New-PortableVariant -Id "full" -Label "completa" -Light $false
}

$indexPath = Join-Path $PortableRootBase "README.txt"
$index = @"
Everend Utensils - versiones portables

light\Everend Utensils\Everend Utensils.exe
  Versión ligera. Incluye descarga de videos con yt-dlp y funciones PDF/imagen.
  La transcripción de audio, FFmpeg y PDF a Word se dejan como componentes opcionales.
  Complemento FFmpeg: output/Everend-Utensils-0.1.0-portable-light-ffmpeg-addon-win-x64.zip

full\Everend Utensils\Everend Utensils.exe
  Versión completa. Incluye las dependencias pesadas de audio/IA y FFmpeg.

También se generan ZIP independientes en output/ para descargar solo la versión deseada.
"@
New-Item -ItemType Directory -Force -Path $PortableRootBase | Out-Null
Set-Content -LiteralPath $indexPath -Value $index -Encoding UTF8
