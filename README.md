<p align="center">
  <img src="assets/brand/everend-utensils-logo.png" width="180" alt="Everend Utensils logo">
</p>

<h1 align="center">Everend Utensils</h1>

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/PySide6-6.6%2B-41CD52?logo=qt&logoColor=white)
![License](https://img.shields.io/badge/license-AGPL--3.0-green)

Suite Open Source de utilidades locales para documentos PDF, imágenes y audio. Everend Utensils ofrece una interfaz de escritorio sencilla y un núcleo de operaciones reutilizable para futuras interfaces de línea de comandos o plugins.

## Qué incluye

- **PDF:** fusionar, dividir, comprimir, extraer texto e imágenes, marcas de agua y conversiones a Word o imágenes.
- **Editor PDF:** previsualización local, edición no destructiva, texto, imágenes, anotaciones, formularios, páginas y firma digital PAdES con P12/PFX.
- **Imágenes:** redimensionar, mejorar con IA mediante Real-ESRGAN, comprimir, recortar, convertir formatos y crear PDF desde varias imágenes.
- **Audio:** transcribir MP3, WAV, OPUS, OGG, M4A, AAC o FLAC con Whisper local (opcional).
- **Videos:** descargar videos individuales autorizados desde proveedores compatibles con `yt-dlp` en MP4 o WebM (opcional).
- **Flujo de trabajo:** arrastrar y soltar, filtrado por compatibilidad, progreso, cancelación y carpetas de salida organizadas.

La aplicación procesa los archivos localmente. La transcripción descarga el modelo de Whisper la primera vez y requiere FFmpeg.

## Inicio rápido

Requisitos: Python 3.10 o superior.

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

Consulta [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md) y [docs/roadmap.md](docs/roadmap.md) antes de añadir una utilidad.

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
