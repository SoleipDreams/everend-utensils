# Arquitectura

Everend Utensils es una aplicación de escritorio local. La interfaz PySide6 coordina un núcleo independiente de Qt, lo que permite reutilizar las operaciones en la app Tauri, la CLI y MCP sin duplicar lógica.

```text
GUI / Tauri / CLI / MCP
       |
OperationService  -> valida solicitudes y coordina salidas
       |
OperationRegistry -> catálogo, categorías y compatibilidad
       |
PDFProcessor | ImageProcessor | AudioProcessor | VideoConverter | VideoDownloader
       |
OutputManager + dependencias locales (pypdf, Pillow, Whisper...)
```

## Añadir una operación

1. Implementa el método en el procesador adecuado o crea uno nuevo en `src/processors/`.
2. Añade un `OperationDefinition` al registro con extensiones, cardinalidad y parámetros.
3. Conecta el caso en `OperationService.run` y define una ruta de salida estable.
4. Añade los controles de configuración en `src/gui/widgets/operation_config.py` si la operación necesita parámetros.
5. Añade una prueba de núcleo en `tests/` que no requiera abrir la ventana.

Cada definición indica cómo trata varios archivos con `batch_mode`:

- `each`: procesa cada archivo por separado. `OperationService` aísla los errores, informa el avance por archivo (`item`) y solo falla si no se completa ninguno. El procesador recibe un único archivo.
- `combine`: une todas las entradas en un resultado, en el orden recibido.
- `single`: admite un solo archivo.

`agent_only` oculta una operación de las interfaces gráficas y la mantiene en MCP y en la CLI. Es el caso de `edit_pdf`, porque las personas usan el editor visual.

`person_only` hace lo contrario: reserva una operación para una persona. Es el caso de `sign_pdf`. El MCP y la CLI no la ofrecen, y `OperationService` y `JobManager` la rechazan si la petición no llega de la aplicación (`from_person`). La cola tampoco ejecuta un trabajo de ese tipo que otro proceso haya escrito en ella.

`windows_certificates.py` firma con los certificados instalados en Windows, incluidos los de una tarjeta o un token con su controlador. La clave no sale de Windows, que es quien pide el PIN. Listarlos no abre ninguna clave ni usa la red. Las pruebas usan almacenes en memoria y nunca el del equipo.

Los nombres de salida se piden a `available_path` o `available_folder` (`src/utils/file_manager.py`), que nunca reemplazan un archivo existente.

Las operaciones deben recibir `Path`, devolver `Path` o datos serializables y lanzar errores accionables. Las dependencias pesadas o opcionales deben cargarse de forma diferida.

## Decisiones de distribución

- La instalación base incluye PDF, imágenes y GUI.
- Audio se instala como extra (`pip install -e ".[audio]"`) porque Whisper requiere más espacio y FFmpeg es un ejecutable externo.
- La conversión de video usa FFmpeg; `pip install -e ".[video]"` instala el binario portátil si el sistema no tiene uno.
- La descarga de videos usa `yt-dlp` como extra (`pip install -e ".[youtube]"`); FFmpeg permite combinar las pistas de mayor calidad.
- El instalador de Windows vive en `packaging/windows/`; el flujo de desarrollo ejecuta directamente el código del checkout.

## Integración MCP local

El servidor MCP reutiliza `OperationRegistry` para publicar una herramienta por operación por lotes. Sus llamadas se validan y se envían a `JobManager`, que ejecuta el mismo `OperationService` de la app. El editor visual queda fuera del catálogo remoto; en su lugar, `edit_pdf` traduce una lista de instrucciones (`src/processors/pdf_edit_script.py`) al mismo manifiesto que exporta el editor.

```text
Cliente MCP (STDIO o Streamable HTTP de loopback)
       |
Servidor MCP -> carpetas aprobadas -> cola SQLite compartida
                                      |
Interfaz Tauri -> BridgeServer -> JobManager FIFO
                                      |
                               OperationService
```

La cola guarda trabajos, progreso e historial en SQLite dentro de la caché local de la aplicación. La base se comparte entre el puente de Tauri y los procesos MCP, serializa la ejecución a un trabajo activo y marca las tareas pendientes o activas como interrumpidas al cerrar el motor. Los procesos comprueban las carpetas autorizadas de nuevo justo antes de leer las entradas.

Los parámetros secretos (`SECRET_PARAMETERS`, hoy `password`) se separan antes de escribir el trabajo. `JobManager` los conserva en memoria y marca el trabajo con su proceso, de modo que ningún otro lo reclama. Si ese proceso termina, el trabajo queda interrumpido.

`batch_mode="compare"` identifica las operaciones que contrastan dos archivos en orden.

El transporte HTTP enlaza únicamente con `127.0.0.1` y valida `Host` y `Origin`. STDIO inicia un proceso separado con el SDK oficial de Python. Configuración, estado del servicio, carpetas autorizadas y cola se exponen en **Configuración → MCP**. La guía de transporte y uso está en [docs/mcp.md](mcp.md).
