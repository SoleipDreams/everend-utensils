# Arquitectura

Everend Utensils es una aplicación de escritorio local. La interfaz PySide6 coordina un núcleo independiente de Qt, lo que permite reutilizar las operaciones en una futura CLI o API sin duplicar lógica.

```text
GUI / futura CLI
       |
OperationService  -> valida solicitudes y coordina salidas
       |
OperationRegistry -> catálogo, categorías y compatibilidad
       |
PDFProcessor | ImageProcessor | AudioProcessor | VideoDownloader
       |
OutputManager + dependencias locales (pypdf, Pillow, Whisper...)
```

## Añadir una operación

1. Implementa el método en el procesador adecuado o crea uno nuevo en `src/processors/`.
2. Añade un `OperationDefinition` al registro con extensiones, cardinalidad y parámetros.
3. Conecta el caso en `OperationService.run` y define una ruta de salida estable.
4. Añade los controles de configuración en `src/gui/widgets/operation_config.py` si la operación necesita parámetros.
5. Añade una prueba de núcleo en `tests/` que no requiera abrir la ventana.

Las operaciones deben recibir `Path`, devolver `Path` o datos serializables y lanzar errores accionables. Las dependencias pesadas o opcionales deben cargarse de forma diferida.

## Decisiones de distribución

- La instalación base incluye PDF, imágenes y GUI.
- Audio se instala como extra (`pip install -e ".[audio]"`) porque Whisper requiere más espacio y FFmpeg es un ejecutable externo.
- La descarga de videos usa `yt-dlp` como extra (`pip install -e ".[youtube]"`); FFmpeg permite combinar las pistas de mayor calidad.
- El instalador de Windows vive en `packaging/windows/`; el flujo de desarrollo ejecuta directamente el código del checkout.
