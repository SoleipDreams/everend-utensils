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

Hecho: organizador de páginas, rangos al dividir, censura permanente, búsqueda y reemplazo, edición de imágenes, opciones de documento, OCR, contraseñas y permisos, marcadores, anotaciones existentes, vista continua, comparación de versiones y tablas a Excel.

Las etapas del editor visual están en el [plan del editor](editor-plan.md); la primera está hecha.

Pendiente, por orden sugerido:

1. Varios documentos en pestañas.
2. Edición de vectores.
3. Reconocer texto sin salir del editor visual. Ahora crea un PDF nuevo que se abre después.
4. Negrita, cursiva y color en una parte de un párrafo original.

Límites conocidos del editor:

- El texto que se edita sobre una página escaneada usa una fuente parecida, porque la original no se puede recuperar.
- El OCR depende de la calidad del escaneado. En Windows usa los idiomas instalados en el sistema.
- El texto inclinado o vertical no se puede cambiar todavía.
- El texto centrado no se vuelve a centrar al cambiar de largo.
- El árabe, el hebreo, el tailandés y otras escrituras que unen o reordenan letras se exportan con un aviso para revisar el espaciado.
- La censura no reconoce texto dentro de imágenes: hay que marcar el área.
- Eliminar una anotación elimina también sus respuestas.
- Editar, cifrar o cambiar los marcadores de un PDF firmado invalida sus firmas. La copia se exporta sin ellas y se informa de quién eran.
- Un PDF que se abre con contraseña se exporta sin ella si no se elige una nueva; el editor lo avisa.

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
- Traducir la descarga desde enlaces y las herramientas recientes, que solo están en español e inglés.
- Revisar con hablantes nativos las traducciones de lotes, herramientas PDF y editor.
- Diseñar un sistema de plugins para que nuevas herramientas no requieran editar un único registro central.
- Preparar publicaciones firmadas para Windows y builds reproducibles para macOS y Linux.

Las dependencias opcionales deben seguir indicando claramente qué instalan y cuándo se necesitan. Las nuevas funciones deben mantener el procesamiento local como comportamiento predeterminado.
