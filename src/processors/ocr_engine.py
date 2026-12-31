"""Reconocimiento de texto local: OCR incluido en Windows o Tesseract si está instalado."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class OcrWord:
    """Palabra reconocida, con su cuadro en píxeles de la imagen."""

    text: str
    x: float
    y: float
    width: float
    height: float
    line: int = 0


class OcrUnavailable(RuntimeError):
    """No hay un motor o un idioma con el que reconocer texto."""


# Lee una ruta de imagen por línea y responde un objeto JSON por línea. PowerShell 5.1 viene
# con Windows y puede usar sus componentes sin instalar nada.
_WINDOWS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$reader = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), (New-Object System.Text.UTF8Encoding $false))
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType = WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Result($operation, $type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
  $task.GetAwaiter().GetResult()
}
$languages = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
[Console]::Out.WriteLine((ConvertTo-Json -Compress @{ languages = $languages; limit = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension }))
[Console]::Out.Flush()
$engine = $null
while ($null -ne ($line = $reader.ReadLine())) {
  try {
    $request = ConvertFrom-Json $line
    if ($null -eq $engine) {
      $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language $request.language))
      if ($null -eq $engine) { throw 'language' }
    }
    $file = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($request.path)) ([Windows.Storage.StorageFile])
    $stream = Wait-Result ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
      $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bitmap = Wait-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      $result = Wait-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    } finally { $stream.Dispose() }
    $words = New-Object System.Collections.ArrayList
    $number = 0
    foreach ($textLine in $result.Lines) { $number++; foreach ($word in $textLine.Words) {
      $box = $word.BoundingRect
      [void]$words.Add(@($word.Text, [math]::Round($box.X, 2), [math]::Round($box.Y, 2), [math]::Round($box.Width, 2), [math]::Round($box.Height, 2), $number))
    } }
    $answer = @{ words = $words }
  } catch { $answer = @{ error = [string]$_.Exception.Message } }
  [Console]::Out.WriteLine((ConvertTo-Json -Compress -Depth 4 $answer))
  [Console]::Out.Flush()
}
"""

_TESSERACT_CODES = {
    "es": "spa", "en": "eng", "fr": "fra", "de": "deu", "pt": "por", "it": "ita",
    "zh": "chi_sim", "ja": "jpn", "ko": "kor", "ru": "rus",
}


def _hidden() -> dict[str, int]:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def choose_language(requested: str, available: Iterable[str]) -> str:
    """Empareja «es» con «es-MX»; con «auto» usa el primer idioma, que es el preferido del sistema."""
    tags = list(available)
    if not tags:
        raise OcrUnavailable(
            "Windows no tiene ningún idioma con reconocimiento de texto. Añade uno en Configuración → Hora e idioma → "
            "Idioma y región, dentro de las opciones del idioma."
        )
    if requested in {"", "auto"}:
        return tags[0]
    wanted = requested.lower()
    match = next((tag for tag in tags if tag.lower() == wanted), None) or next(
        (tag for tag in tags if tag.lower().split("-")[0] == wanted.split("-")[0]), None
    )
    if match is None:
        raise OcrUnavailable(
            f"El reconocimiento de texto no está instalado para «{requested}». Disponibles: {', '.join(tags)}. "
            "Añade el idioma en Configuración → Hora e idioma → Idioma y región."
        )
    return match


def parse_tesseract(table: str) -> list[OcrWord]:
    words = []
    lines: dict[tuple[str, ...], int] = {}
    for row in table.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) >= 12 and cells[0] == "5" and cells[11].strip() and float(cells[10]) >= 30:
            words.append(OcrWord(cells[11].strip(), *(float(value) for value in cells[6:10]), lines.setdefault(tuple(cells[1:5]), len(lines) + 1)))
    return words


class OcrSession:
    """Mantiene abierto el motor mientras se procesa un documento."""

    def __init__(self, language: str = "auto") -> None:
        self._process: Optional[subprocess.Popen[str]] = None
        self._tesseract = ""
        self.max_dimension = 10000
        if sys.platform == "win32":
            self._start_windows(language)
            return
        self._tesseract = shutil.which("tesseract") or ""
        if not self._tesseract:
            raise OcrUnavailable("Instala Tesseract con el gestor de paquetes de tu sistema para reconocer texto.")
        listed = subprocess.run([self._tesseract, "--list-langs"], capture_output=True, text=True, timeout=30).stdout.split()
        code = _TESSERACT_CODES.get(language.split("-")[0], language)
        if language in {"", "auto"}:
            code = next((item for item in ("spa", "eng") if item in listed), "eng")
        if code not in listed:
            raise OcrUnavailable(f"Tesseract no tiene instalado el idioma «{code}».")
        self.language = code

    def _start_windows(self, language: str) -> None:
        shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        self._process = subprocess.Popen(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", **_hidden(),
        )
        try:
            line = self._process.stdout.readline()
            if not line:
                raise OcrUnavailable("El reconocimiento de texto de Windows no está disponible en este equipo.")
            greeting = json.loads(line)
            self.max_dimension = int(greeting["limit"])
            languages = greeting["languages"]
            self.language = choose_language(language, [languages] if isinstance(languages, str) else languages)
        except BaseException:
            self.close()
            raise

    def recognize(self, image: Path) -> list[OcrWord]:
        if self._tesseract:
            result = subprocess.run(
                [self._tesseract, str(image), "stdout", "-l", self.language, "tsv"],
                capture_output=True, text=True, encoding="utf-8", timeout=300,
            )
            if result.returncode:
                raise RuntimeError(f"Tesseract no pudo leer la página: {result.stderr.strip()[-300:]}")
            return parse_tesseract(result.stdout)
        assert self._process and self._process.stdin and self._process.stdout
        self._process.stdin.write(json.dumps({"path": str(image), "language": self.language}) + "\n")
        self._process.stdin.flush()
        line = self._process.stdout.readline()
        if not line:
            raise RuntimeError("El reconocimiento de texto se detuvo de forma inesperada.")
        answer = json.loads(line)
        if "error" in answer:
            raise RuntimeError(f"No se pudo reconocer el texto de la página: {answer['error']}")
        return [OcrWord(str(word[0]), *(float(value) for value in word[1:5]), int(word[5])) for word in answer["words"] or []]

    def close(self) -> None:
        if self._process:
            if self._process.stdin:
                try:
                    self._process.stdin.close()
                except OSError:
                    pass
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
            if self._process.stdout:
                self._process.stdout.close()

    def __enter__(self) -> "OcrSession":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
