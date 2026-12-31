# Historial de cambios

## [Unreleased]

### Varios archivos

- Las operaciones de un archivo aceptan ahora varios archivos o carpetas. Cada archivo se procesa por separado: si uno falla, los demás continúan y se puede reintentar solo el fallido.
- La lista de archivos permite añadir, quitar y reordenar, y muestra el progreso y los resultados por archivo.
- Extraer imágenes puede omitir repetidas y pequeñas. Dividir acepta rangos de páginas. Comprimir ofrece tres niveles.
- Los resultados nunca reemplazan un archivo existente.

### Editor PDF

- La censura elimina el texto, los píxeles, los vectores, las anotaciones y los valores de formulario que cubre.
- Buscar y reemplazar en todo el documento, creación de objetos arrastrando, edición de las imágenes del PDF, recorte, encabezado, pie, numeración, marca de agua y metadatos.
- El texto editado conserva su línea base e interlineado. Las fuentes estándar sin incrustar ya no bloquean la exportación.

### IA y automatización

- Nuevas herramientas MCP `inspect_pdf`, `run_edit_pdf` y `wait_for_job`, y procesamiento de carpetas completas.
- Nuevo comando `everend` con salida JSON.

### Marca

- Nuevo logo en la aplicación, los iconos y el README.

### Correcciones

- La marca de agua fallaba siempre.
- Cancelar no detenía la conversión de video ni las tareas de IA a mitad de un archivo.
- La comprobación de procesos en Windows podía interrumpir el trabajo de otra instancia.

### Proyecto

- Preparación del repositorio para contribuciones Open Source.
- Metadatos de paquete y comando `everend-utensils`.
- Documentación de arquitectura, desarrollo y hoja de ruta.

## [0.1.0] - 2026-07-29

- Operaciones iniciales para PDF, imágenes y transcripción de audio.
