<p align="center">
  <img src="assets/brand/everend-utensils-logo.png" width="180" alt="Everend Utensils logo">
</p>

<h1 align="center">Everend Utensils</h1>

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/PySide6-6.6%2B-41CD52?logo=qt&logoColor=white)
![License](https://img.shields.io/badge/license-AGPL--3.0-green)

Suite Open Source de utilidades locales para documentos PDF, imágenes y audio. Everend Utensils ofrece una interfaz de escritorio sencilla y un núcleo de operaciones reutilizable para futuras interfaces de línea de comandos o plugins.

## Qué incluye

- **PDF:** fusionar, dividir, comprimir, extraer texto e imágenes, marcas de agua, reconocimiento de texto (OCR), comparación de versiones, contraseñas, firma digital de varios archivos, revisión de firmas y conversiones a Word, Excel o imágenes.
- **Editor PDF:** previsualización local, edición no destructiva, texto, imágenes, anotaciones, formularios, páginas y firma digital PAdES con un archivo P12/PFX o con un certificado instalado en Windows, incluidos los de una tarjeta o un token.
- **Imágenes:** redimensionar, mejorar con IA mediante Real-ESRGAN, comprimir, recortar, convertir formatos y crear PDF desde varias imágenes.
- **Audio:** transcribir MP3, WAV, OPUS, OGG, M4A, AAC o FLAC con Whisper local (opcional).
- **Videos:** convertir videos entre MP4, MOV, MKV, WebM y AVI con perfiles H.264 o ProRes para edición; descargar videos individuales autorizados con `yt-dlp` (opcional).
- **Flujo de trabajo:** arrastrar y soltar, filtrado por compatibilidad, progreso, cancelación y carpetas de salida organizadas.
- **Varios archivos:** añade archivos o carpetas completas; cada archivo se procesa por separado y un error no detiene a los demás.
- **CLI:** comando `everend` con salida JSON para scripts y agentes de IA.
- **MCP local:** operaciones por STDIO o Streamable HTTP en loopback, con carpetas aprobadas, cola FIFO e historial compartido.

La aplicación procesa los archivos localmente. La transcripción descarga el modelo de Whisper la primera vez y requiere FFmpeg. La conversión de video usa FFmpeg y puede instalarlo desde la interfaz.

## Descargar para Windows

Descarga el [instalador de la versión 0.1.0-alpha.2](https://github.com/SoleipDreams/everend-utensils/releases/download/v0.1.0-alpha.2/Everend-Utensils-0.1.0-alpha.2-windows-x64-setup.exe) para Windows x64 (260 MB). Incluye todas las herramientas, FFmpeg y la transcripción; no hace falta instalar Python.

Es una versión de prueba y el instalador todavía no está firmado digitalmente, así que Windows puede mostrar un aviso antes de abrirlo. Las [notas de la versión](https://github.com/SoleipDreams/everend-utensils/releases/tag/v0.1.0-alpha.2) incluyen la suma SHA-256 para comprobar la descarga. Windows puede requerir Microsoft Edge WebView2 Runtime.

Las versiones portables anteriores siguen en la [alpha.1](https://github.com/SoleipDreams/everend-utensils/releases/tag/v0.1.0-alpha.1).

## Inicio rápido

Requisitos: Python 3.11 o superior.

```bash
git clone <URL_DEL_REPOSITORIO>
cd everend-utensils
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e .
python main.py
```

También puedes ejecutar `everend-utensils` después de la instalación.

### Mejora de imágenes con IA

La primera mejora descarga el runtime portátil oficial de Real-ESRGAN y sus modelos desde GitHub, y los guarda en la caché local del usuario. Las siguientes ejecuciones reutilizan esos archivos sin volver a descargarlos. En Windows no requiere instalar PyTorch ni CUDA.

### Audio opcional

```bash
pip install -e ".[audio]"
```

Instala FFmpeg con el gestor de paquetes de tu sistema o consulta [INSTALL_AUDIO.md](INSTALL_AUDIO.md). En Windows, la distribución empaquetada puede incluirlo en `resources/ffmpeg/`.

### Conversión de video

La conversión es local y requiere FFmpeg. Si no está disponible en el sistema o en la distribución, la herramienta ofrece instalarlo automáticamente. También puedes instalar el binario portátil con:

```bash
pip install -e ".[video]"
```

MP4 usa H.264 para una reproducción compatible; el perfil **Edición · ProRes 422** genera un MOV intermedio de mayor tamaño para trabajar en un editor.

### Descarga de videos opcional

```bash
pip install -e ".[youtube]"
```

Para combinar video y audio separados en la mejor calidad, instala FFmpeg. La opción admite cualquier URL de video compatible con `yt-dlp`. Si ejecutas Everend desde Python, `yt-dlp` se instala automáticamente al iniciar la primera descarga. En el instalador `.exe` queda incluido durante el build. Usa esta herramienta únicamente con contenido cuya descarga tengas autorización para realizar.

## Desarrollo

```bash
pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

El entorno virtual local debe vivir en `.venv/` y los resultados generados en `output/`; ambos están excluidos de Git. En Windows también puedes usar `dev_everend_utensils.bat` para lanzar la aplicación desde el entorno del proyecto.

Consulta [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md) y [docs/roadmap.md](docs/roadmap.md) antes de añadir una utilidad. Lo que hay que comprobar a mano está en [docs/manual-tests.md](docs/manual-tests.md).

Para usar Everend desde una IA, un cliente MCP o la terminal, consulta [docs/mcp.md](docs/mcp.md).

## Estructura

```text
everend-utensils/
├── main.py                  # Punto de entrada de escritorio
├── pyproject.toml           # Metadatos, dependencias y comando everend-utensils
├── src/
│   ├── core/                # Contratos, catálogo y orquestación
│   ├── processors/          # Operaciones PDF, imágenes y audio
│   ├── gui/                 # Ventana y widgets PySide6
│   └── utils/               # Configuración y gestión de archivos
├── tests/                   # Pruebas del núcleo sin abrir la GUI
├── packaging/windows/       # Configuración del instalador Windows
└── docs/                    # Arquitectura y hoja de ruta
```

## Licencia

Everend Utensils se distribuye bajo la [GNU Affero General Public License v3](LICENSE). El código publicado originalmente bajo MIT conserva su aviso en [LICENSE.MIT](LICENSE.MIT), y las dependencias de terceros conservan sus propias licencias; consulta [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Estado

El proyecto está en fase alpha. La API interna puede cambiar mientras se consolida el sistema de operaciones y plugins. Las ideas y contribuciones son bienvenidas mediante issues y pull requests.
