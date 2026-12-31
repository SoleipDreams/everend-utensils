# MCP local

Everend Utensils puede exponer sus operaciones por Model Context Protocol (MCP) para que clientes locales como Codex, Claude Code y otras aplicaciones compatibles trabajen con el motor instalado. Las operaciones siguen ejecutándose con los procesadores reales de la aplicación.

## Requisitos

- Python 3.11 o superior.
- La dependencia `mcp` instalada con el proyecto (`pip install -e .`).
- El motor de Everend Utensils disponible.

El servidor HTTP está desactivado por defecto. Se configura desde **Configuración → MCP**.

## Transportes

### STDIO

El cliente MCP inicia su propio proceso local. Copia el bloque de configuración que muestra la pestaña MCP y pégalo en la configuración del cliente. STDIO es útil para herramientas que administran servidores MCP como subprocesos.

En desarrollo, el bloque incluye la ruta de Python del entorno virtual y `PYTHONPATH` del repositorio. En la aplicación instalada, apunta al sidecar empaquetado.

### Streamable HTTP

Al activar **Streamable HTTP**, la aplicación inicia un endpoint solo de loopback, por defecto:

```text
http://127.0.0.1:8765/mcp
```

El puerto se puede cambiar desde la misma pestaña. El servidor escucha en `127.0.0.1`; comprueba `Host` y rechaza los encabezados `Origin` que no correspondan a localhost. No se configura acceso remoto, túnel ni autenticación para redes externas.

## Herramientas expuestas

El catálogo crea un MCP tool `run_<operation_id>` para cada operación del registro. Los argumentos y sus validaciones se generan desde el catálogo; las rutas de entrada deben pertenecer a una carpeta aprobada.

Herramientas compartidas:

- `list_approved_folders`: muestra las carpetas aprobadas desde la app.
- `list_approved_files`: lista rutas y metadatos dentro de una carpeta aprobada; no devuelve contenidos de archivos.
- `inspect_pdf`: lee un PDF sin modificarlo. Devuelve páginas, medidas, texto y campos de formulario.
- `wait_for_job`: espera a que un trabajo termine y devuelve su resultado.
- `list_jobs`, `get_job` y `cancel_job`: consultan o cancelan trabajos de la cola local.

### Varios archivos en una llamada

Las herramientas `run_*` aceptan una lista de rutas (`input_files`) o una carpeta aprobada (`input_folder`), con `pattern` y `recursive` opcionales:

```json
{ "input_folder": "C:\\Documentos\\Facturas", "pattern": "*.pdf", "recursive": true }
```

Las operaciones que trabajan archivo por archivo continúan aunque uno falle. La respuesta incluye `failed_files` con el motivo de cada fallo, y el trabajo solo termina como `failed` si no se pudo procesar ninguno.

### Resultado y espera

Cada llamada espera hasta 20 segundos (`wait_seconds`) y devuelve el resultado si el trabajo ya terminó. Si sigue en curso, devuelve su identificador y el campo `next_step` indica qué herramienta usar después. Los estados son `queued`, `running`, `completed`, `failed`, `cancelled` e `interrupted`.

### Editar un PDF con instrucciones

`run_edit_pdf` aplica una lista de ediciones a una copia. El original no se modifica. Conviene llamar antes a `inspect_pdf` para conocer el texto, los campos y las medidas.

```json
{
  "input_files": ["C:\\Documentos\\contrato.pdf"],
  "edits": [
    { "action": "replace_text", "find": "ACME", "replace": "Everend" },
    { "action": "redact", "find": "cuenta 0000" },
    { "action": "fill_form", "fields": { "nombre": "Ana" } },
    { "action": "document", "page_numbers": true }
  ]
}
```

Acciones disponibles: `replace_text`, `add_text`, `highlight`, `underline`, `strikeout`, `redact`, `add_image`, `edit_image`, `replace_image`, `delete_image`, `add_note`, `add_link`, `fill_form`, `rotate_pages`, `delete_pages`, `arrange_pages`, `add_signature_field`, `bookmarks` y `document`. Las páginas empiezan en 1 y se numeran según el original. Las coordenadas son puntos desde la esquina superior izquierda.

`replace_text` conserva la forma del párrafo sin que haya que indicarla:

- El texto centrado sigue centrado en el mismo punto y el alineado a la derecha crece hacia la izquierda, también dentro de una celda.
- Los superíndices y subíndices mantienen su altura y su tamaño.
- Las sangrías, viñetas y numeraciones siguen en su sitio, y cada celda y cada elemento de una lista se edita por separado.
- El texto inclinado o vertical no se cambia y se informa con el aviso `text_locked`.

`replace_text` escribe con la fuente original y solo cambia las letras buscadas. Si algo ajeno a la edición fuera a cambiar, la operación falla y no genera el archivo. Lo que hubo que ajustar llega en `warnings`, como mensajes, y en `warning_details`, con esta forma:

```json
{
  "page": 1,
  "object_id": "edit-0",
  "code": "letters_substituted",
  "message": "La fuente «Calibri» no tiene la letra «Ž». Se escribió con «Calibri Regular».",
  "font": "Calibri",
  "replacement": "Calibri Regular",
  "characters": "Ž"
}
```

`page` y `object_id` son `null` si el aviso no corresponde a un lugar concreto. Los códigos son:

| Código | Significado |
|---|---|
| `letters_substituted` | Faltaban letras en la fuente y solo esas se escribieron con otra |
| `font_substituted` | La fuente original no se pudo reutilizar |
| `text_expanded` | El texto usa más líneas o espacio libre que antes |
| `text_shrunk` | El texto no cabía ni con el espacio libre y se redujo |
| `text_locked` | Coincidencias que no se cambiaron, por estar inclinadas o en una anotación |
| `text_not_visible` | El texto nuevo no se distingue del fondo |
| `text_not_searchable` | Algunos caracteres se ven bien, pero pueden fallar al buscar o copiar |
| `complex_script` | Escritura con letras que se unen o reordenan; conviene revisar el resultado |
| `not_found` | No se encontró el texto buscado |
| `text_in_metadata` | El texto censurado también aparece en los metadatos o marcadores |

`redact` elimina el contenido, no solo lo cubre. Se ejecuta antes que las demás ediciones, se comprueba en el archivo generado y falla si no encuentra el texto. No reconoce texto dentro de imágenes: en documentos escaneados hay que indicar el área o usar antes `run_ocr_pdf`.

Para cambiar una imagen que ya está en el PDF, `inspect_pdf` devuelve en cada página `image_list`, con el `id`, la posición y las apariciones de hasta 50 imágenes. `blocked` indica lo que no se puede hacer con una imagen y el motivo.

- `edit_image` recibe `page` e `image` y cambia lo que se indique: `x`, `y`, `width`, `height`, `rotate` (grados en sentido horario), `flip` (`horizontal`, `vertical` o `both`), `opacity` (0 a 1) y `crop` (fracciones que se quitan de cada lado, por ejemplo `{ "left": 0.1 }`). El recorte elimina los píxeles ocultos de esa imagen.
- `replace_image` recibe además `image_path` y `fit`: `fit` conserva la imagen completa, `fill` llena el espacio y `stretch` la deforma.
- `delete_image` la quita.

Si la misma imagen aparece varias veces, solo cambia la indicada. Con `all: true` cambian todas; mover y cambiar de tamaño se hace una por una.

### Documentos escaneados, comparación y tablas

- `run_ocr_pdf` crea una copia con texto buscable. `inspect_pdf` indica en `scanned_pages` cuándo hace falta. En Windows usa el reconocimiento incluido en el sistema, con los idiomas que tenga instalados; en macOS y Linux necesita Tesseract.
- `run_compare_pdfs` recibe dos archivos, primero la versión anterior. La respuesta incluye `comparison`, con hasta 100 diferencias y su página, además de un PDF con los cambios marcados.
- `run_pdf_tables_to_excel` guarda una hoja por tabla.

### Firmas digitales

- `run_review_signatures` indica quién firmó cada PDF, cuándo, si el documento cambió después y qué cambios admite. No crea archivos. No comprueba la identidad de quien firmó ni la validez legal.
- La acción `add_signature_field` de `run_edit_pdf` deja un campo preparado para que una persona lo firme.
- Ninguna herramienta firma, elige un certificado ni recibe su contraseña. Solo firma una persona, desde la aplicación: con el editor o con **Firmar PDF** (`sign_pdf`), que ni el MCP ni la CLI ofrecen ni ejecutan.
- Las operaciones que reescriben un PDF firmado (editar, comprimir, dividir, fusionar, proteger y similares) quitan las firmas de la copia, porque dejarían de ser válidas. La respuesta lo indica en `removed_signatures` y `warnings`. El original no cambia.

### Documentos en serie y nombres según el contenido

Las dos herramientas admiten `preview_only: true`, que devuelve la propuesta en `plan` sin crear archivos.

- `run_fill_series` crea un documento por cada fila de una tabla. Recibe la plantilla PDF en `input_files` y la tabla `.xlsx` o `.csv` en `table`, también dentro de una carpeta aprobada. La plantilla puede tener campos de formulario o marcas como `{{nombre}}` y `«nombre»`.
  - `matching` une cada dato con su columna: `{"nombre": "Nombre completo", "cargo": ""}`. `""` lo deja en blanco y `null` no lo cambia. Lo que no se indica se une por el nombre.
  - `sheet`, `rows` (`"2-10,15"`), `name_pattern` (`"Constancia {nombre}"`) y `join` (un solo PDF) son opcionales.
  - La propuesta no incluye el contenido de las filas, y el historial guarda solo sus números y los nombres de los archivos creados.
- `run_rename_by_content` crea copias con un nombre formado por la fecha, el tipo, el número y el emisor que encuentra en cada PDF. Los datos dudosos se señalan y no se usan.
  - `name_pattern` admite `{fecha}`, `{tipo}`, `{numero}`, `{emisor}` y `{original}`; `folders` admite `none`, `year` o `issuer`.
  - `names` fija el nombre de un archivo (`{"C:/docs/scan1.pdf": "2024/Factura F001-12"}`) y `skip` deja archivos fuera.
  - Cambiar el nombre de los originales solo es posible desde la aplicación.

### Ocultar datos personales

`run_redact_personal_data` busca datos personales en uno o varios PDF y los elimina de una copia.

1. Llama con `preview_only: true`. La respuesta trae en `plan.files` los hallazgos de cada archivo: `id`, categoría, confianza (`sure` o `possible`), páginas y el valor enmascarado. `notices` avisa de lo que no se pudo leer.
2. Muéstralos a la persona y repite la llamada con `confirm` y los `id` que confirme. Con `same_value` (activado) se oculta ese valor en todo el archivo. Si el archivo cambió desde la propuesta, la operación falla.

- `private_words` añade nombres o palabras. No se guardan en el historial. Si se usaron en la propuesta, hay que repetirlas al confirmar.
- `categories` oculta sin revisión todo lo seguro de esas categorías; `include_possible` añade lo dudoso. Es solo para cuando la persona lo pide así.
- La categoría `unread` son zonas que parecen texto, o imágenes, que nadie pudo leer. También se pueden confirmar para taparlas.
- La copia se vuelve a abrir y se comprueba. Si algún dato confirmado todavía se puede extraer, no se entrega.
- La búsqueda no es exhaustiva. Pide siempre a la persona que revise la copia.

### Contraseñas

`run_protect_pdf` y `run_unlock_pdf` reciben `password`. La contraseña no se escribe en la cola ni en el historial: solo existe en la memoria del proceso que recibió la petición, así que ese mismo proceso ejecuta el trabajo. El cliente de IA sí la ve, igual que cualquier otro argumento.

En la línea de comandos, `--set password=…` puede quedar en el historial de la terminal. Para evitarlo, envía los ajustes con `--params -` por la entrada estándar.

## Línea de comandos

El comando `everend` ofrece las mismas operaciones a personas, scripts y agentes con acceso a una terminal. No usa la cola ni las carpetas aprobadas: trabaja con los permisos de quien lo ejecuta.

```bash
everend tools
everend describe extract_images
everend run extract_images ./facturas --recursive --set min_size=100 --output ./salida
everend inspect contrato.pdf --json
everend run edit_pdf contrato.pdf --params cambios.json --json
```

Con `--json`, la salida estándar contiene un único objeto JSON y el progreso va a la salida de errores. Desde el código fuente equivale a `python -m src.agent_cli`.

Códigos de salida: `0` todo correcto, `1` la operación falló, `2` argumentos no válidos y `3` lote parcial, con algunos archivos fallidos.

### Escanear fotos de documentos

`run_scan_photos` convierte fotos en un PDF. Basta con indicar los archivos:

```json
{ "input_files": ["C:\\Fotos\\contrato_1.jpg", "C:\\Fotos\\contrato_2.jpg"] }
```

Si no se ven los cuatro bordes de la hoja, usa la foto completa y lo cuenta en `warnings`. Para revisar antes, `preview_only: true` devuelve por foto las esquinas (`corners`), la seguridad (`confidence`), si conviene revisarla (`needs_review`), el modo y el giro. Lo que haga falta corregir se envía en `photos`, y el orden de las páginas en `order`:

```json
{
  "input_files": ["C:\\Fotos\\a.jpg", "C:\\Fotos\\b.jpg"],
  "order": ["b.jpg", "a.jpg"],
  "photos": [{ "file": "a.jpg", "corners": [[0.1, 0.08], [0.92, 0.1], [0.9, 0.95], [0.07, 0.93]], "rotation": 0, "mode": "bw" }]
}
```

Las esquinas son fracciones de la foto derecha, desde la de arriba a la izquierda y en el sentido del reloj. Los metadatos del teléfono, como la ubicación, no pasan al PDF.

## Archivos y cola

1. Abre **Configuración → MCP**.
2. Usa **Autorizar carpeta** y selecciona una carpeta que contenga archivos de demostración u otros archivos que quieras procesar.
3. Copia la ruta de salida configurada en **Resultados**; los MCP tools escriben en esa carpeta.
4. Desde el cliente, llama primero a `list_approved_folders` y `list_approved_files` para descubrir entradas válidas.
5. Ejecuta la herramienta deseada, con archivos concretos o con una carpeta completa. El trabajo se añade a una cola persistente FIFO que permite un único trabajo activo entre la aplicación y los servidores MCP locales.

El historial conserva parámetros (excepto contraseñas), estado, rutas y resultados, no copias de los archivos. Cerrar la ventana la oculta en la bandeja y mantiene el motor disponible. Seleccionar **Salir** en el menú contextual detiene el motor; los trabajos pendientes o activos quedan marcados como interrumpidos y no se reanudan automáticamente al iniciar otra vez.

## Inicio de Windows

La opción **Inicio de Windows** está en la pestaña de preferencias generales. Permanece desactivada por defecto. Cuando se activa en la aplicación instalada, Windows abre Everend Utensils minimizada en la bandeja. Esta opción no se habilita en la compilación de desarrollo.

## Resolución de problemas

- **SDK MCP no instalado**: instala las dependencias del proyecto en el mismo entorno Python que usa la aplicación. La línea de dependencias es `mcp>=2.2,<3`.
- **No se pudo abrir el puerto**: revisa si otro proceso está usando ese puerto o selecciona otro entre 1024 y 65535.
- **No se encuentra el archivo**: confirma que su carpeta siga aprobada y que la ruta devuelta por `list_approved_files` sea la que envías.
- **Trabajo interrumpido**: reinicia la operación desde el cliente; el motor no repite trabajos automáticamente.
