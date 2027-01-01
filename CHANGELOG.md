# Historial de cambios

## [Unreleased]

## [0.1.0-alpha.2] - 2027-01-01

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

### Herramientas del día a día

- **Ocultar datos personales:** busca documentos de identidad, correos, teléfonos, cuentas, tarjetas y las palabras que indiques. Elimina de una copia solo lo que confirmes y comprueba que ya no se pueda extraer.
- **Rellenar en serie:** una plantilla PDF y una tabla de Excel o CSV generan un documento por fila, con vista previa.
- **Ordenar y renombrar:** propone nombres según la fecha, el tipo, el número y el emisor. Crea copias, o cambia el nombre de los originales y permite deshacerlo.
- **Escanear con el celular:** convierte fotos de documentos en un PDF recto, recortado, sin sombras y con texto buscable.
- **Firmar PDF:** firma varios archivos con un archivo de certificado, un certificado de Windows, un DNIe o un token. Windows pide el PIN; la aplicación no lo recibe. El sello de tiempo es opcional y está desactivado.

### Imágenes

- **Mejorar imagen con IA:** las ampliaciones ×2 y ×3 ya no salen con partes descolocadas.

### Aplicación instalada

- Los archivos y carpetas con tildes, «ñ» u otros alfabetos en su nombre se abren correctamente.
- El motor se instala descomprimido, así que la aplicación ya no espera a que se extraiga en cada inicio.

### Editor PDF

- Al abrir un PDF con cambios guardados, un aviso dice de cuándo son y permite continuar o empezar desde el original, sin perderlos.
- La censura elimina el texto, los píxeles, los vectores, las anotaciones y los valores de formulario que cubre.
- Buscar y reemplazar en todo el documento, creación de objetos arrastrando, edición de las imágenes del PDF, recorte, encabezado, pie, numeración, marca de agua y metadatos.
- Marcadores: crear, renombrar, ordenar y anidar. Las anotaciones que ya tiene el PDF se pueden editar o eliminar.
- «Guardar como» puede proteger la copia con contraseña y permisos.
- Vista continua de páginas. La búsqueda incluye los textos añadidos y reemplazar conserva las líneas cortas del párrafo.
- Las páginas escaneadas ofrecen reconocer su texto. Al editarlo, el texto nuevo sustituye también los píxeles del escaneado.
- **Texto:** cambiar una palabra ya no borra las líneas vecinas ni los enlaces. Se reutilizan las fuentes incrustadas y, si les falta una letra, solo esa cambia de fuente. Si algo ajeno a la edición fuera a cambiar, la exportación se detiene.
- **Imágenes:** se editan en su sitio, sin cambiar su capa, su color ni el peso del archivo. Se admiten WebP y la orientación de las fotos.
- **Firmas:** al exportar un PDF firmado se muestra qué firmas invalidan los cambios, y se elige entre quitarlas, volver a firmar o cancelar. Si no se cambió nada, se conservan. Nueva herramienta «Revisar firmas».
- **Manejo:** un clic coloca el cursor, Tab pasa al párrafo siguiente y Escape cancela. Las imágenes se arrastran en un gesto y mantienen sus proporciones. Reemplazar permite revisar cada resultado.
- **Resultado real:** mientras editas, la página muestra lo mismo que tendrá el PDF exportado, con su fuente y con cada texto en su sitio. Los avisos aparecen junto al objeto.
- **Barra de formato:** fuente, tamaño, color, negrita, cursiva y alineación para una palabra o para el párrafo. Se conservan los textos centrados, los superíndices y los límites de las tablas.
- **Lista de cambios:** muestra el antes y el después, y cada cambio se puede deshacer por separado.
- **Cambiar imágenes:** reemplazar con doble clic, soltando un archivo o pegando; recortar, voltear, girar y ajustar la opacidad.
- **Ventana de firmas:** quién firmó, qué firmas invalidan los cambios, y volver a firmar con el certificado propio.
- **Buscar:** «ano» encuentra «año», pero «año» solo encuentra «año».
- **Avisos:** después de exportar se indica qué hubo que ajustar y en qué página. El texto inclinado o vertical explica por qué no se puede cambiar todavía.
- El texto editado conserva su línea base e interlineado. Las fuentes estándar sin incrustar ya no bloquean la exportación.

### IA y automatización

- Nuevas herramientas MCP `inspect_pdf`, `run_edit_pdf` y `wait_for_job`, y procesamiento de carpetas completas.
- Nuevo comando `everend` con salida JSON.
- `run_edit_pdf` puede reemplazar los marcadores del documento, cambiar imágenes existentes y preparar campos de firma. Una IA puede revisar firmas, pero no firmar.
- Las herramientas que proponen cambios aceptan `preview_only`, que devuelve la propuesta sin crear archivos. Los datos personales llegan enmascarados.
- Buscar, reemplazar y censurar un texto encuentra también los guiones que algunas fuentes, como Arial, guardan de otra forma.
- Cancelar un trabajo ya no provoca un error en el motor.
- Los avisos llegan también en `warning_details`, con página, objeto y código.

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
