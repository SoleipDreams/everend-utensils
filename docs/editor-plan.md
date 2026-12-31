# Plan del editor de PDF: textos, imágenes y firma

Objetivo: cambiar un texto o una imagen de un PDF de forma rápida y segura, y firmar digitalmente si hace falta.

## Reglas para todas las etapas

- Ningún cambio altera contenido que el usuario no tocó. Si ocurre, la exportación se detiene y lo explica.
- El original nunca se reemplaza.
- Los avisos indican la página y el objeto, y aparecen al editar, no solo al exportar.
- La app, MCP y la línea de comandos reciben los mismos avisos.

## Decisiones

Elegidas por el responsable del producto:

- **Texto:** se escribe directamente sobre la página.
- **Fuente sin una letra, o texto que no cabe:** ajustar y avisar, con el antes y el después.
- **Firma:** archivo de certificado, certificado de Windows, DNIe o token, y firma visual.
- **Herramientas nuevas:** rellenar en serie, ordenar y renombrar, escanear con el celular y ocultar datos personales.

Valores propuestos mientras no se indique otra cosa:

- Solo se sustituyen las letras que faltan, con la fuente de Windows equivalente si existe.
- El texto que no cabe crece hacia el espacio libre antes de reducirse.
- El texto inclinado o vertical se bloquea con una explicación hasta que se pueda escribir bien.
- Una imagen nueva se ajusta sin deformarse, y rellenar el hueco queda a un clic.
- Un cambio en una imagen repetida afecta solo a esa. Cambiar todas es una acción aparte.
- Recortar una imagen elimina la parte oculta.
- Las firmas que una edición invalida se quitan de la copia y se informa de quién eran. Nunca se copia ni se imita la firma de otra persona.
- Una IA puede revisar firmas y preparar una firma, pero solo una persona firma, desde la app.

## Etapa 1: que nada se pierda (hecha)

Cuatro bloques en paralelo, cada uno en su rama.

| Bloque | Contenido | Archivos principales |
|---|---|---|
| Motor de texto | No borrar líneas vecinas ni enlaces; comprobar pérdidas; aceptar fuentes incrustadas válidas; sustituir solo las letras que faltan; avisos en el resultado | `src/processors/pdf_editor_processor.py` (texto y fuentes), `pdf_edit_script.py` |
| Motor de imágenes | Identificar cada imagen sin confundirla; editarla en su sitio, sin cambiar el orden de capas, la calidad ni el tamaño del archivo; WebP y orientación de fotos | módulo nuevo `src/processors/pdf_image_edit.py`, zona de imágenes del motor |
| Firma | Módulo propio; revisar firmas; quitar las que se invalidan y decirlo; corregir página, recorte y PDF certificados | módulo nuevo `src/processors/pdf_signature.py` |
| Manejo del editor | Escape, Tab y Ctrl+Enter; no marcar cambios al hacer clic; texto blanco visible; arrastrar en un gesto; mantener proporción | `frontend/src/editor/` |

## Etapa 2: que sea rápido (hecha)

1. Resultado real en la página mientras se edita, generado por el motor.
2. Barra flotante con fuente, tamaño, color, negrita, cursiva y alineación para la selección.
3. Reemplazar una imagen con doble clic, arrastrando un archivo o pegando. Recortar, voltear, girar y opacidad.
4. Lista de cambios con el antes y el después al exportar.
5. Ventana de firma: quién firmó, volver a firmar con el certificado propio y colocar el sello.
6. Buscar y reemplazar con lista de revisión, mayúsculas y palabra completa.
7. Reconocer texto centrado, a la derecha, inclinado, superíndices, viñetas y límites de tabla.

Límites que quedan:

- El texto inclinado o vertical se reconoce, pero sigue bloqueado.
- Mientras se arrastra una foto, el texto que tiene encima se mueve con ella hasta que llega la vista real.
- Si ninguna fuente tiene un carácter, el motivo aparece al exportar y no mientras se escribe.
- Las imágenes inclinadas no se pueden recortar.

## Etapa 3: herramientas del día a día (hecha)

1. **Ocultar datos personales:** propone lo encontrado y censura solo lo que la persona confirma.
2. **Rellenar en serie:** una plantilla PDF y un Excel generan un documento por fila.
3. **Ordenar y renombrar:** propone nombres según el contenido, con vista previa y opción de deshacer.
4. **Escanear con el celular:** endereza, recorta, limpia sombras y reconoce el texto de fotos.
5. **Firmar PDF** y **Revisar firmas** como herramientas propias, también por lotes.

## Etapa 4: certificados del sistema (falta la prueba con una tarjeta real)

- Certificados instalados en Windows.
- DNIe y tokens, a través de Windows y del controlador de cada tarjeta. No hizo falta una dependencia nueva. Solo se ha probado con certificados temporales: queda comprobarlo con una tarjeta y un lector reales.
- Sello de tiempo, desactivado de forma predeterminada porque usa Internet.

La validez legal de una firma depende del certificado y de las normas de cada país. No se afirmará sin una revisión especializada.
