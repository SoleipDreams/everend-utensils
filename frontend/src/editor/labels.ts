import type { Language } from "../i18n";

const en = {
  title: "PDF Editor", back: "Back", loading: "Preparing document...", password: "This PDF is protected",
  passwordHint: "Enter its password. It will not be stored.", open: "Open", wrongPassword: "The PDF could not be opened.",
  pages: "Pages", properties: "Properties", overview: "Document", overviewDescription: "Changes here apply to the exported PDF.", saveAs: "Save as", saveProgress: "Save progress", progressSaved: "Progress saved", exported: "PDF exported", openFile: "Open file", openFolder: "Open folder", close: "Close",
  groupEdit: "Edit", groupInsert: "Insert", groupAnnotate: "Annotate", groupPages: "Forms and page",
  select: "Select", text: "Text", edit: "Edit text", image: "Image", signature: "Signature", ink: "Pen",
  highlight: "Highlight", underline: "Underline", strikeout: "Strike out", rectangle: "Rectangle", ellipse: "Ellipse", line: "Line",
  arrow: "Arrow", note: "Note", link: "Link", redact: "Redact", stamp: "Stamp", form: "Form field", crop: "Crop", shape: "Shape",
  undo: "Undo", redo: "Redo", delete: "Delete", duplicate: "Duplicate", rotate: "Rotate", blank: "Blank page",
  importPdf: "Import PDFs", imagePage: "Pages from images", extractPages: "Extract selected pages", watermark: "Watermark", header: "Header", footer: "Footer",
  numbers: "Number pages", metadata: "Metadata", metadataTitle: "Title", metadataAuthor: "Author", metadataSubject: "Subject", fonts: "Fonts", images: "Images", textElements: "Text", noFonts: "No fonts detected", flattenForms: "Flatten forms", flattenAnnotations: "Flatten annotations",
  headerFooter: "Header, footer and watermark", cropSection: "Crop current page", cropHint: "Drag on the page to mark the visible area.", cropDraw: "Draw crop", cropAll: "Apply to all pages", cropRemove: "Remove crop", documentInfo: "File details",
  exportDescription: "Configure compression, document options, and additional files.", compression: "Compression", compressionDescription: "Choose whether to prioritize a smaller file or keep the content uncompressed.", compressed: "Compressed", compressedDescription: "Reduces the PDF size with stream compression and optimization.", uncompressed: "Uncompressed", uncompressedDescription: "Leaves streams uncompressed. The resulting file may be larger.", documentOptions: "Document options", documentOptionsDescription: "Choose how annotations and fields should be handled before export.", flattenAnnotationsDescription: "Bakes annotations into the final PDF content.", flattenFormsDescription: "Turns fillable fields into fixed content.", additionalOutputs: "Additional files", additionalOutputsDescription: "Generate useful copies alongside the exported PDF.", signatureDescription: "Add a PAdES digital signature to the exported document.", enableSignature: "Enable PAdES digital signature", digitalSign: "PAdES digital signature", certificate: "P12/PFX certificate", certificatePassword: "Password",
  tsa: "Optional TSA", visibleSignature: "Visible signature", export: "Export PDF", cancel: "Cancel",
  signedWarning: "This PDF contains signatures. Editing it may invalidate them.", xfaWarning: "XFA forms are visible but not editable.",
  find: "Find", findPlaceholder: "Find in the document", replacePlaceholder: "Replace with", replace: "Replace", replaceAll: "Replace all", previous: "Previous", next: "Next", noResults: "No results",
  zoomIn: "Zoom in", zoomOut: "Zoom out", fitWidth: "Fit width", fitPage: "Fit page", actualSize: "Actual size", goToPage: "Go to page",
  width: "Width", height: "Height", rotation: "Rotation", layer: "Layer", fieldType: "Type", name: "Name", help: "Help", value: "Value", options: "Options (comma separated)", required: "Required", readOnly: "Read only",
  fieldText: "Text", fieldMultiline: "Multiline text", fieldCheckbox: "Checkbox", fieldRadio: "Radio button", fieldCombo: "Drop-down", fieldList: "List", fieldSignature: "Signature",
  font: "Font", bold: "Bold", italic: "Italic", fontSize: "Font size", alignment: "Alignment", left: "Left", center: "Center", right: "Right", justify: "Justify",
  color: "Color", fill: "Fill", filled: "Fill shape", strokeWidth: "Line width", opacity: "Opacity", keepProportion: "Keep proportions", border: "Border",
  alignLeft: "Align left", alignCenter: "Align center", alignRight: "Align right", backward: "Send backward", forward: "Bring forward", lock: "Lock", unlock: "Unlock", move: "Move",
  replaceImage: "Replace image", deleteImage: "Delete image", deleteText: "Delete this text", revert: "Revert change", imageDeleted: "The image is removed on export.",
  redactionHint: "Text, images and drawings below this box are permanently removed on export.",
  newText: "New text", noteText: "Note", stampText: "APPROVED", approved: "APPROVED", confidential: "CONFIDENTIAL", draft: "DRAFT", paid: "PAID", reviewed: "REVIEWED",
  editHint: "Click a paragraph to edit it, or an image to replace, move or delete it.", drawHint: "Drag on the page to place it. Press Esc to cancel.", markHint: "Drag over the text, or click a paragraph.",
};

const es: typeof en = {
  title: "Editor PDF", back: "Volver", loading: "Preparando el documento...", password: "Este PDF está protegido",
  passwordHint: "Introduce la contraseña para abrirlo. No se guardará.", open: "Abrir", wrongPassword: "No se pudo abrir el PDF.",
  pages: "Páginas", properties: "Propiedades", overview: "Documento", overviewDescription: "Estos cambios se aplican al PDF exportado.", saveAs: "Guardar como", saveProgress: "Guardar progreso", progressSaved: "Progreso guardado", exported: "PDF exportado", openFile: "Abrir archivo", openFolder: "Abrir carpeta", close: "Cerrar",
  groupEdit: "Editar", groupInsert: "Insertar", groupAnnotate: "Anotar", groupPages: "Formularios y página",
  select: "Seleccionar", text: "Texto", edit: "Editar texto", image: "Imagen", signature: "Firma", ink: "Lápiz",
  highlight: "Resaltar", underline: "Subrayar", strikeout: "Tachar", rectangle: "Rectángulo", ellipse: "Elipse", line: "Línea",
  arrow: "Flecha", note: "Nota", link: "Enlace", redact: "Censurar", stamp: "Sello", form: "Campo", crop: "Recortar", shape: "Forma",
  undo: "Deshacer", redo: "Rehacer", delete: "Eliminar", duplicate: "Duplicar", rotate: "Rotar", blank: "Página en blanco",
  importPdf: "Importar PDF", imagePage: "Páginas desde imágenes", extractPages: "Extraer páginas seleccionadas", watermark: "Marca de agua", header: "Encabezado", footer: "Pie de página",
  numbers: "Numerar páginas", metadata: "Metadatos", metadataTitle: "Título", metadataAuthor: "Autor", metadataSubject: "Asunto", fonts: "Fuentes", images: "Imágenes", textElements: "Textos", noFonts: "No se detectaron fuentes", flattenForms: "Aplanar formularios", flattenAnnotations: "Aplanar anotaciones",
  headerFooter: "Encabezado, pie y marca de agua", cropSection: "Recortar la página actual", cropHint: "Arrastra sobre la página para marcar el área visible.", cropDraw: "Dibujar recorte", cropAll: "Aplicar a todas las páginas", cropRemove: "Quitar recorte", documentInfo: "Datos del archivo",
  exportDescription: "Configura la compresión, las opciones del documento y los archivos adicionales.", compression: "Compresión", compressionDescription: "Elige si quieres priorizar un archivo más pequeño o conservar el contenido sin comprimir.", compressed: "Con compresión", compressedDescription: "Reduce el tamaño del PDF aplicando optimización y compresión de streams.", uncompressed: "Sin compresión", uncompressedDescription: "No comprime los streams. Puede generar un archivo más grande.", documentOptions: "Opciones del documento", documentOptionsDescription: "Decide cómo tratar anotaciones y campos antes de exportar.", flattenAnnotationsDescription: "Integra las anotaciones en el contenido final del PDF.", flattenFormsDescription: "Convierte los campos rellenables en contenido fijo.", additionalOutputs: "Archivos adicionales", additionalOutputsDescription: "Genera copias útiles junto con el PDF exportado.", signatureDescription: "Añade una firma digital PAdES al documento exportado.", enableSignature: "Activar firma digital PAdES", digitalSign: "Firma digital PAdES", certificate: "Certificado P12/PFX", certificatePassword: "Contraseña",
  tsa: "TSA opcional", visibleSignature: "Firma visible", export: "Exportar PDF", cancel: "Cancelar",
  signedWarning: "Este PDF contiene firmas. Editarlo puede invalidarlas.", xfaWarning: "Los formularios XFA se muestran, pero no son editables.",
  find: "Buscar", findPlaceholder: "Buscar en el documento", replacePlaceholder: "Reemplazar con", replace: "Reemplazar", replaceAll: "Reemplazar todo", previous: "Anterior", next: "Siguiente", noResults: "Sin resultados",
  zoomIn: "Acercar", zoomOut: "Alejar", fitWidth: "Ajustar al ancho", fitPage: "Ajustar a la página", actualSize: "Tamaño real", goToPage: "Ir a la página",
  width: "Ancho", height: "Alto", rotation: "Rotación", layer: "Capa", fieldType: "Tipo", name: "Nombre", help: "Ayuda", value: "Valor", options: "Opciones (separadas por comas)", required: "Obligatorio", readOnly: "Solo lectura",
  fieldText: "Texto", fieldMultiline: "Texto de varias líneas", fieldCheckbox: "Casilla", fieldRadio: "Botón de opción", fieldCombo: "Desplegable", fieldList: "Lista", fieldSignature: "Firma",
  font: "Fuente", bold: "Negrita", italic: "Cursiva", fontSize: "Tamaño de fuente", alignment: "Alineación", left: "Izquierda", center: "Centro", right: "Derecha", justify: "Justificado",
  color: "Color", fill: "Relleno", filled: "Rellenar forma", strokeWidth: "Grosor de línea", opacity: "Opacidad", keepProportion: "Mantener proporciones", border: "Borde",
  alignLeft: "Alinear a la izquierda", alignCenter: "Alinear al centro", alignRight: "Alinear a la derecha", backward: "Enviar atrás", forward: "Traer adelante", lock: "Bloquear", unlock: "Desbloquear", move: "Mover",
  replaceImage: "Reemplazar imagen", deleteImage: "Eliminar imagen", deleteText: "Eliminar este texto", revert: "Revertir cambio", imageDeleted: "La imagen se quitará al exportar.",
  redactionHint: "El texto, las imágenes y los dibujos bajo este cuadro se eliminan de forma permanente al exportar.",
  newText: "Nuevo texto", noteText: "Nota", stampText: "APROBADO", approved: "APROBADO", confidential: "CONFIDENCIAL", draft: "BORRADOR", paid: "PAGADO", reviewed: "REVISADO",
  editHint: "Haz clic en un párrafo para editarlo, o en una imagen para reemplazarla, moverla o eliminarla.", drawHint: "Arrastra sobre la página para colocarlo. Pulsa Esc para cancelar.", markHint: "Arrastra sobre el texto o haz clic en un párrafo.",
};

export type EditorLabels = typeof en;
export function copyFor(language: Language): EditorLabels { return language === "es" ? es : en; }

export function objectTypeLabel(type: string, c: EditorLabels): string {
  const names: Record<string, string> = {
    text: c.text, edit_text: c.edit, image: c.image, edit_image: c.image, signature_visual: c.signature, ink: c.ink, highlight: c.highlight,
    underline: c.underline, strikeout: c.strikeout, shape: c.shape, note: c.note, link: c.link, redaction: c.redact, stamp: c.stamp, form_field: c.form,
  };
  return names[type] || type;
}
