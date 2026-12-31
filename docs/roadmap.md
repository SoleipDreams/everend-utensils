# Hoja de ruta de ampliaciones

## Objetivo

Ampliar Everend Utensils con herramientas útiles para PDF, imágenes, audio y video, manteniendo el procesamiento local y reutilizando el núcleo de operaciones existente.

## Punto de retomada: funciones para toda la aplicación

La siguiente etapa debería empezar por las funciones transversales. Estas forman una base común para trabajar con varias operaciones, guardar ajustes y retomar tareas sin recorrer de nuevo toda la interfaz.

### 1. Presets

- Guardar parámetros por operación con un nombre propio.
- Crear, editar, duplicar y eliminar presets.
- Incluir algunos presets iniciales, por ejemplo, «Comprimir para correo» o «Transcribir en español».
- Permitir aplicar un preset a un archivo o a un grupo de archivos.

### 2. Historial

- Guardar fecha, operación, estado, duración y rutas de entrada y salida de cada trabajo.
- Permitir abrir el resultado o su carpeta desde el historial.
- Volver a ejecutar una operación con los mismos parámetros; si falta el archivo original, pedir que se seleccione de nuevo.
- Permitir borrar el historial y conservar sus registros en almacenamiento local.
- Guardar metadatos de trabajo, no copias del contenido de los archivos.

### 3. Colas de trabajo

- Añadir varios trabajos y archivos a una cola.
- Mostrar estado por trabajo: pendiente, procesando, completado, cancelado o con error.
- Permitir cambiar el orden, cancelar un trabajo pendiente o detener el que está en curso.
- Empezar con procesamiento secuencial para mantener un uso predecible de memoria y CPU; evaluar concurrencia más adelante.
- Reintentar trabajos fallidos desde su registro.

### 4. Acceso rápido

- Marcar operaciones como favoritas y mostrar las más usadas.
- Fijar presets para iniciar un flujo de trabajo con pocos pasos.
- Ofrecer acceso a trabajos recientes y a sus resultados.
- Permitir repetir la última operación conservando sus parámetros, con confirmación cuando corresponda.

### Base compartida

Antes de separar estas funciones, definir un registro local común de trabajo con identificador, operación, parámetros, archivos, estado, progreso, marcas de tiempo, resultado y error. La cola y el historial deben apoyarse en ese registro para que el estado no se duplique. Las operaciones seguirán usando el contrato `OperationRequest` / `OperationResult`.

## Ampliaciones por apartado

### PDF

Hecho: organizador de páginas, rangos al dividir, censura permanente, búsqueda y reemplazo, edición de imágenes y opciones de documento.

Pendiente, por orden sugerido:

1. OCR para hacer buscables y editables los documentos escaneados.
2. Proteger con contraseña y permisos desde el editor.
3. Marcadores: crear, renombrar y ordenar.
4. Modificar las anotaciones que ya existen en el PDF.
5. Vista continua de páginas y varios documentos en pestañas.
6. Comparar dos versiones de un documento.
7. Exportación de tablas de PDF a Excel.
8. Edición de vectores.

Límites conocidos del editor:

- Reemplazar texto vuelve a distribuir las líneas del párrafo. En MCP y en la CLI solo se reescribe la línea afectada cuando el texto cabe; falta llevarlo al editor visual.
- La búsqueda no incluye los textos añadidos en la sesión.
- Las imágenes incrustadas directamente en la página se pueden reemplazar o borrar, pero no mover.
- La negrita o la cursiva no se aplica a una parte de un párrafo original.
- La censura no reconoce texto dentro de imágenes: hay que marcar el área.

### Imágenes

- Quitar o cambiar fondos con procesamiento local.
- Limpiar metadatos EXIF antes de compartir una imagen.
- Comparar la imagen original con el resultado de la mejora o el recorte.

### Audio

- Exportar transcripciones con marcas de tiempo a SRT y VTT.
- Identificar hablantes y separar sus intervenciones.
- Reducir ruido antes de transcribir.

### Video

- Recortar segmentos sin convertir todo el archivo cuando el formato lo permita.
- Extraer la pista de audio a MP3 o WAV.
- Convertir entre MP4, MOV, MKV, WebM y AVI con perfiles compatibles y ProRes para edición.
- Comprimir con controles sencillos de calidad y tamaño.
- Extraer subtítulos o crear archivos SRT y VTT.

## Orden sugerido de trabajo

1. Definir y persistir el registro común de trabajos.
2. Añadir presets y permitir aplicarlos al flujo actual.
3. Construir la cola secuencial con progreso, cancelación y reintento.
4. Añadir el historial a partir de los mismos registros de la cola.
5. Incorporar favoritos, presets fijados y acceso a resultados recientes.
6. Continuar con las ampliaciones específicas de PDF, imágenes, audio y video.

## Otras tareas ya contempladas

- Añadir rotación, filtros y metadatos de imagen al registro visible en la GUI.
- Completar cobertura de pruebas para errores, cancelación y nombres de salida.
- Traducir los textos nuevos de lotes y del editor a los ocho idiomas que aún los muestran en inglés.
- Diseñar un sistema de plugins para que nuevas herramientas no requieran editar un único registro central.
- Preparar publicaciones firmadas para Windows y builds reproducibles para macOS y Linux.

Las dependencias opcionales deben seguir indicando claramente qué instalan y cuándo se necesitan. Las nuevas funciones deben mantener el procesamiento local como comportamiento predeterminado.
