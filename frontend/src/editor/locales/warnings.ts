import type { Language } from "../../i18n";

/** What the engine had to adjust, by code. Its own messages are only in Spanish. */
const en = {
  warningsTitle: "Adjusted in the exported PDF",
  textLocked: "This text cannot be changed yet: it is slanted or vertical, or belongs to an annotation, stamp or form field.",
  warnFont: "The font {font} could not be reused, so the text uses {replacement}.",
  warnLetters: "The font {font} lacks these letters: {characters}. Only they use {replacement}.",
  warnExpanded: "The new text takes more room than the original.",
  warnShrunk: "The new text did not fit, so its size was reduced.",
  warnInvisible: "The new text cannot be told apart from the background.",
  warnSearch: "The text looks right, but searching or copying these characters may fail: {characters}",
  warnScript: "This script joins or reorders its letters. Check the spacing of the result.",
  warnImageAmbiguous: "Several images were in the same place. The top one was changed.",
  warnImageOpacity: "The image belongs to a semitransparent group, so its opacity is limited.",
  warnImageOutside: "The image is outside the page and will not be seen.",
  warnImageProportion: "The image is slanted, so it was resized without distorting it.",
  warnImageKept: "The complete original image is still in the file, because it appears elsewhere in the document.",
};

export type WarningLabels = typeof en;

const es: WarningLabels = {
  warningsTitle: "Ajustes en el PDF exportado",
  textLocked: "Este texto todavía no se puede cambiar: está inclinado o es vertical, o pertenece a una anotación, un sello o un campo de formulario.",
  warnFont: "No se pudo reutilizar la fuente {font}, así que el texto usa {replacement}.",
  warnLetters: "La fuente {font} no tiene estas letras: {characters}. Solo ellas usan {replacement}.",
  warnExpanded: "El texto nuevo ocupa más espacio que el original.",
  warnShrunk: "El texto nuevo no cabía, así que se redujo su tamaño.",
  warnInvisible: "El texto nuevo no se distingue del fondo.",
  warnSearch: "El texto se ve bien, pero al buscar o copiar pueden fallar estos caracteres: {characters}",
  warnScript: "Esta escritura une o reordena sus letras. Revisa el espaciado del resultado.",
  warnImageAmbiguous: "Había varias imágenes en el mismo lugar. Se cambió la que está encima.",
  warnImageOpacity: "La imagen pertenece a un grupo semitransparente, así que su opacidad tiene un límite.",
  warnImageOutside: "La imagen queda fuera de la página y no se verá.",
  warnImageProportion: "La imagen está inclinada, así que cambió de tamaño sin deformarse.",
  warnImageKept: "La imagen original completa sigue en el archivo, porque aparece en otro lugar del documento.",
};

const fr: WarningLabels = {
  warningsTitle: "Ajustements dans le PDF exporté",
  textLocked: "Ce texte ne peut pas encore être modifié : il est incliné ou vertical, ou appartient à une annotation, un tampon ou un champ de formulaire.",
  warnFont: "La police {font} n'a pas pu être réutilisée ; le texte utilise {replacement}.",
  warnLetters: "La police {font} ne contient pas ces lettres : {characters}. Elles seules utilisent {replacement}.",
  warnExpanded: "Le nouveau texte occupe plus de place que l'original.",
  warnShrunk: "Le nouveau texte ne tenait pas ; sa taille a été réduite.",
  warnInvisible: "Le nouveau texte ne se distingue pas du fond.",
  warnSearch: "Le texte s'affiche bien, mais la recherche ou la copie de ces caractères peut échouer : {characters}",
  warnScript: "Cette écriture lie ou réordonne ses lettres. Vérifiez l'espacement du résultat.",
  warnImageAmbiguous: "Plusieurs images se trouvaient au même endroit. Celle du dessus a été modifiée.",
  warnImageOpacity: "L'image appartient à un groupe semi-transparent ; son opacité est limitée.",
  warnImageOutside: "L'image est hors de la page et ne sera pas visible.",
  warnImageProportion: "L'image est inclinée ; elle a été redimensionnée sans déformation.",
  warnImageKept: "L'image originale complète reste dans le fichier, car elle apparaît ailleurs dans le document.",
};

const de: WarningLabels = {
  warningsTitle: "Anpassungen im exportierten PDF",
  textLocked: "Dieser Text kann noch nicht geändert werden: Er ist geneigt oder vertikal oder gehört zu einer Anmerkung, einem Stempel oder einem Formularfeld.",
  warnFont: "Die Schriftart {font} konnte nicht wiederverwendet werden, daher nutzt der Text {replacement}.",
  warnLetters: "Der Schriftart {font} fehlen diese Buchstaben: {characters}. Nur sie nutzen {replacement}.",
  warnExpanded: "Der neue Text braucht mehr Platz als das Original.",
  warnShrunk: "Der neue Text passte nicht, daher wurde er verkleinert.",
  warnInvisible: "Der neue Text hebt sich nicht vom Hintergrund ab.",
  warnSearch: "Der Text sieht richtig aus, aber Suchen oder Kopieren kann bei diesen Zeichen fehlschlagen: {characters}",
  warnScript: "Diese Schrift verbindet oder ordnet ihre Buchstaben um. Prüfe die Abstände im Ergebnis.",
  warnImageAmbiguous: "An derselben Stelle lagen mehrere Bilder. Das oberste wurde geändert.",
  warnImageOpacity: "Das Bild gehört zu einer halbtransparenten Gruppe, daher ist seine Deckkraft begrenzt.",
  warnImageOutside: "Das Bild liegt außerhalb der Seite und ist nicht sichtbar.",
  warnImageProportion: "Das Bild ist geneigt, daher wurde seine Größe ohne Verzerrung geändert.",
  warnImageKept: "Das vollständige Originalbild bleibt in der Datei, weil es an anderer Stelle im Dokument vorkommt.",
};

const pt: WarningLabels = {
  warningsTitle: "Ajustes no PDF exportado",
  textLocked: "Este texto ainda não pode ser alterado: está inclinado ou é vertical, ou pertence a uma anotação, um carimbo ou um campo de formulário.",
  warnFont: "Não foi possível reutilizar a fonte {font}, então o texto usa {replacement}.",
  warnLetters: "A fonte {font} não tem estas letras: {characters}. Só elas usam {replacement}.",
  warnExpanded: "O novo texto ocupa mais espaço que o original.",
  warnShrunk: "O novo texto não cabia, então seu tamanho foi reduzido.",
  warnInvisible: "O novo texto não se distingue do fundo.",
  warnSearch: "O texto aparece bem, mas buscar ou copiar estes caracteres pode falhar: {characters}",
  warnScript: "Esta escrita une ou reordena suas letras. Verifique o espaçamento do resultado.",
  warnImageAmbiguous: "Havia várias imagens no mesmo lugar. A de cima foi alterada.",
  warnImageOpacity: "A imagem pertence a um grupo semitransparente, então sua opacidade é limitada.",
  warnImageOutside: "A imagem fica fora da página e não será vista.",
  warnImageProportion: "A imagem está inclinada, então foi redimensionada sem deformar.",
  warnImageKept: "A imagem original completa continua no arquivo, porque aparece em outro lugar do documento.",
};

const it: WarningLabels = {
  warningsTitle: "Modifiche nel PDF esportato",
  textLocked: "Questo testo non si può ancora modificare: è inclinato o verticale, oppure appartiene a un'annotazione, un timbro o un campo modulo.",
  warnFont: "Non è stato possibile riutilizzare il font {font}, quindi il testo usa {replacement}.",
  warnLetters: "Al font {font} mancano queste lettere: {characters}. Solo queste usano {replacement}.",
  warnExpanded: "Il nuovo testo occupa più spazio dell'originale.",
  warnShrunk: "Il nuovo testo non ci stava, quindi è stato rimpicciolito.",
  warnInvisible: "Il nuovo testo non si distingue dallo sfondo.",
  warnSearch: "Il testo si vede bene, ma la ricerca o la copia di questi caratteri può non riuscire: {characters}",
  warnScript: "Questa scrittura unisce o riordina le lettere. Controlla la spaziatura del risultato.",
  warnImageAmbiguous: "C'erano più immagini nello stesso punto. È stata modificata quella in primo piano.",
  warnImageOpacity: "L'immagine appartiene a un gruppo semitrasparente, quindi la sua opacità è limitata.",
  warnImageOutside: "L'immagine è fuori dalla pagina e non si vedrà.",
  warnImageProportion: "L'immagine è inclinata, quindi è stata ridimensionata senza deformarla.",
  warnImageKept: "L'immagine originale completa resta nel file, perché compare in un altro punto del documento.",
};

const zh: WarningLabels = {
  warningsTitle: "导出的 PDF 中的调整",
  textLocked: "此文本暂时无法更改：它是倾斜或竖排文本，或者属于注释、图章或表单字段。",
  warnFont: "无法重复使用字体 {font}，因此文本使用 {replacement}。",
  warnLetters: "字体 {font} 缺少这些字符：{characters}。仅这些字符使用 {replacement}。",
  warnExpanded: "新文本占用的空间比原文多。",
  warnShrunk: "新文本放不下，因此缩小了字号。",
  warnInvisible: "新文本与背景无法区分。",
  warnSearch: "文本显示正常，但搜索或复制这些字符时可能失败：{characters}",
  warnScript: "这种文字会连接或重排字母。请检查结果的间距。",
  warnImageAmbiguous: "同一位置有多张图片。已更改最上面的一张。",
  warnImageOpacity: "该图片属于半透明组，因此不透明度受到限制。",
  warnImageOutside: "图片位于页面之外，将不可见。",
  warnImageProportion: "该图片是倾斜的，因此在调整大小时保持了比例。",
  warnImageKept: "完整的原始图片仍保留在文件中，因为它还出现在文档的其他位置。",
};

const ja: WarningLabels = {
  warningsTitle: "書き出した PDF での調整",
  textLocked: "このテキストはまだ変更できません。傾いているか縦書き、または注釈、スタンプ、フォームフィールドの一部です。",
  warnFont: "フォント {font} を再利用できなかったため、テキストには {replacement} を使用しました。",
  warnLetters: "フォント {font} には次の文字がありません：{characters}。その文字だけ {replacement} を使用しました。",
  warnExpanded: "新しいテキストは元のテキストより広い場所を使います。",
  warnShrunk: "新しいテキストが収まらないため、サイズを小さくしました。",
  warnInvisible: "新しいテキストが背景と見分けられません。",
  warnSearch: "表示は正常ですが、次の文字は検索やコピーに失敗することがあります：{characters}",
  warnScript: "この文字体系は文字を連結または並べ替えます。結果の間隔を確認してください。",
  warnImageAmbiguous: "同じ場所に複数の画像がありました。一番上の画像を変更しました。",
  warnImageOpacity: "画像が半透明のグループに含まれるため、不透明度に上限があります。",
  warnImageOutside: "画像がページの外にあるため表示されません。",
  warnImageProportion: "画像が傾いているため、ゆがめずにサイズを変更しました。",
  warnImageKept: "元の画像全体は文書の別の場所でも使われているため、ファイル内に残っています。",
};

const ko: WarningLabels = {
  warningsTitle: "내보낸 PDF에서 조정된 내용",
  textLocked: "이 텍스트는 아직 변경할 수 없습니다. 기울어져 있거나 세로쓰기이거나, 주석, 스탬프 또는 양식 필드에 속합니다.",
  warnFont: "글꼴 {font}을(를) 다시 사용할 수 없어 텍스트에 {replacement}을(를) 사용했습니다.",
  warnLetters: "글꼴 {font}에 다음 문자가 없습니다: {characters}. 해당 문자에만 {replacement}을(를) 사용했습니다.",
  warnExpanded: "새 텍스트가 원본보다 더 많은 공간을 차지합니다.",
  warnShrunk: "새 텍스트가 들어가지 않아 크기를 줄였습니다.",
  warnInvisible: "새 텍스트가 배경과 구분되지 않습니다.",
  warnSearch: "텍스트는 정상적으로 보이지만 다음 문자는 검색이나 복사가 안 될 수 있습니다: {characters}",
  warnScript: "이 문자는 글자가 연결되거나 순서가 바뀝니다. 결과의 간격을 확인하세요.",
  warnImageAmbiguous: "같은 위치에 이미지가 여러 개 있어 맨 위 이미지를 변경했습니다.",
  warnImageOpacity: "이미지가 반투명 그룹에 속해 있어 불투명도가 제한됩니다.",
  warnImageOutside: "이미지가 페이지 밖에 있어 보이지 않습니다.",
  warnImageProportion: "이미지가 기울어져 있어 왜곡 없이 크기를 조정했습니다.",
  warnImageKept: "원본 이미지 전체가 문서의 다른 곳에도 나오므로 파일에 남아 있습니다.",
};

const ru: WarningLabels = {
  warningsTitle: "Что изменено в экспортированном PDF",
  textLocked: "Этот текст пока нельзя изменить: он наклонный или вертикальный либо относится к аннотации, штампу или полю формы.",
  warnFont: "Шрифт {font} не удалось использовать повторно, поэтому текст набран шрифтом {replacement}.",
  warnLetters: "В шрифте {font} нет этих букв: {characters}. Только для них использован {replacement}.",
  warnExpanded: "Новый текст занимает больше места, чем исходный.",
  warnShrunk: "Новый текст не помещался, поэтому его размер уменьшен.",
  warnInvisible: "Новый текст не отличается от фона.",
  warnSearch: "Текст выглядит правильно, но поиск или копирование этих символов может не работать: {characters}",
  warnScript: "В этой письменности буквы соединяются или меняют порядок. Проверьте интервалы в результате.",
  warnImageAmbiguous: "В одном месте было несколько изображений. Изменено верхнее.",
  warnImageOpacity: "Изображение входит в полупрозрачную группу, поэтому его непрозрачность ограничена.",
  warnImageOutside: "Изображение находится за пределами страницы и не будет видно.",
  warnImageProportion: "Изображение наклонено, поэтому его размер изменён без искажения.",
  warnImageKept: "Полное исходное изображение остаётся в файле, так как используется в другом месте документа.",
};

export const warningLabels: Record<Language, WarningLabels> = { en, es, fr, de, pt, it, zh, ja, ko, ru };
