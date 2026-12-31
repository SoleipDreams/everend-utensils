# Historial de cambios

## [Unreleased]

### Varios archivos

- Las operaciones de un archivo aceptan ahora varios archivos o carpetas. Cada archivo se procesa por separado: si uno falla, los demás continúan y se puede reintentar solo el fallido.
- La lista de archivos permite añadir, quitar y reordenar, y muestra el progreso y los resultados por archivo.
- Extraer imágenes puede omitir repetidas y pequeñas. Dividir acepta rangos de páginas. Comprimir ofrece tres niveles.
- Los resultados nunca reemplazan un archivo existente.

### Herramientas nuevas para PDF

- **Reconocer texto (OCR):** hace buscables los documentos escaneados sin cambiar su aspecto. Usa el reconocimiento incluido en Windows, o Tesseract en otros sistemas.
- **Comparar PDFs:** marca las diferencias de texto, imágenes y páginas entre dos versiones.
- **Tablas a Excel:** guarda cada tabla en una hoja, también en documentos escaneados después del OCR.
- **Proteger PDF** y **Quitar contraseña:** cifrado AES-256 y permisos. Las contraseñas no se guardan en el historial.

### Aplicación instalada

- Los archivos y carpetas con tildes, «ñ» u otros alfabetos en su nombre se abren correctamente.
- El motor se instala descomprimido, así que la aplicación ya no espera a que se extraiga en cada inicio.

### Editor PDF

- La censura elimina el texto, los píxeles, los vectores, las anotaciones y los valores de formulario que cubre.
- Buscar y reemplazar en todo el documento, creación de objetos arrastrando, edición de las imágenes del PDF, recorte, encabezado, pie, numeración, marca de agua y metadatos.
- Marcadores: crear, renombrar, ordenar y anidar. Las anotaciones que ya tiene el PDF se pueden editar o eliminar.
- «Guardar como» puede proteger la copia con contraseña y permisos.
- Vista continua de páginas. La búsqueda incluye los textos añadidos y reemplazar conserva las líneas cortas del párrafo.
- Las páginas escaneadas ofrecen reconocer su texto. Al editarlo, el texto nuevo sustituye también los píxeles del escaneado.
- El texto editado conserva su línea base e interlineado. Las fuentes estándar sin incrustar ya no bloquean la exportación.

### IA y automatización

- Nuevas herramientas MCP `inspect_pdf`, `run_edit_pdf` y `wait_for_job`, y procesamiento de carpetas completas.
- Nuevo comando `everend` con salida JSON.
- `run_edit_pdf` puede reemplazar los marcadores del documento.

### Idiomas

- Los textos del trabajo por lotes, de las herramientas nuevas y del editor PDF están en los diez idiomas.

### Marca

- Nuevo logo en la aplicación, los iconos y el README.

### Correcciones

- La marca de agua fallaba siempre.
- Al editar un párrafo se recortaban las tildes de las mayúsculas de la primera línea.
- Los textos en chino, japonés o coreano podían faltar en el PDF exportado.
- Cancelar no detenía la conversión de video ni las tareas de IA a mitad de un archivo.
- La comprobación de procesos en Windows podía interrumpir el trabajo de otra instancia.

### Proyecto

- Preparación del repositorio para contribuciones Open Source.
- Metadatos de paquete y comando `everend-utensils`.
- Documentación de arquitectura, desarrollo y hoja de ruta.

## [0.1.0] - 2026-07-29

- Operaciones iniciales para PDF, imágenes y transcripción de audio.
