import type { Language } from "../../i18n";

/** Texts about working directly on the page, together so that all languages change at once. */
const en = {
  textEditHint: "Type on the page. Enter: line break. Tab / Shift+Tab: next or previous paragraph. Ctrl+Enter or click outside: accept. Esc: cancel.",
  objectHint: "Drag to move. Corners keep the proportions; hold Shift to free them. Click again or Alt+click: select what is below.",
  fontFailed: "The font {fonts} could not be loaded. A similar one is shown while you edit.",
  matchCase: "Match case", wholeWord: "Whole word", reviewMatches: "Review matches", acceptMatch: "Replace this match", acceptAll: "Accept all", skipAll: "Skip all", replaceCount: "Replace {count}", showMoreMatches: "Show more matches",
  linkSize: "Link width and height", restoreProportions: "Restore proportions",
  copyImageBlocked: "An original image of the PDF cannot be copied yet, because the editor can only move, replace or delete it. To repeat it, insert it from a file.",
  copyAnnotationBlocked: "The original annotations of the PDF cannot be copied. Create a new one with the Annotate tools.",
  dropImage: "Images cannot be placed by dropping them yet. Use Image to insert one, or select an image of the PDF and choose Replace image.",
  dropPdf: "A PDF cannot be dropped on the page. Use Import PDFs in the Pages panel to add its pages.",
  dropOther: "{name} was not added: the editor only accepts images ({formats}) and PDF files, from their buttons.",
  imageUnreadable: "{name} could not be used as an image: {reason}",
};

export type HandlingLabels = typeof en;

const es: HandlingLabels = {
  textEditHint: "Escribe sobre la página. Enter: salto de línea. Tab / Mayús+Tab: párrafo siguiente o anterior. Ctrl+Enter o clic fuera: aceptar. Esc: cancelar.",
  objectHint: "Arrastra para mover. Las esquinas mantienen las proporciones; con Mayús quedan libres. Otro clic o Alt+clic: seleccionar lo que está debajo.",
  fontFailed: "No se pudo cargar la fuente {fonts}. Mientras editas se muestra una similar.",
  matchCase: "Distinguir mayúsculas", wholeWord: "Palabra completa", reviewMatches: "Revisar resultados", acceptMatch: "Reemplazar este resultado", acceptAll: "Aceptar todos", skipAll: "Omitir todos", replaceCount: "Reemplazar {count}", showMoreMatches: "Mostrar más resultados",
  linkSize: "Vincular ancho y alto", restoreProportions: "Restaurar proporciones",
  copyImageBlocked: "Todavía no se puede copiar una imagen original del PDF: el editor solo puede moverla, reemplazarla o eliminarla. Para repetirla, insértala desde un archivo.",
  copyAnnotationBlocked: "Las anotaciones originales del PDF no se pueden copiar. Crea una nueva con las herramientas de Anotar.",
  dropImage: "Todavía no se pueden colocar imágenes soltándolas. Usa Imagen para insertar una, o selecciona una imagen del PDF y elige Reemplazar imagen.",
  dropPdf: "No se puede soltar un PDF sobre la página. Usa Importar PDF en el panel Páginas para añadir sus páginas.",
  dropOther: "No se añadió {name}: el editor solo acepta imágenes ({formats}) y archivos PDF, desde sus botones.",
  imageUnreadable: "No se pudo usar {name} como imagen: {reason}",
};

const fr: HandlingLabels = {
  textEditHint: "Écrivez sur la page. Entrée : saut de ligne. Tab / Maj+Tab : paragraphe suivant ou précédent. Ctrl+Entrée ou clic à l'extérieur : valider. Échap : annuler.",
  objectHint: "Faites glisser pour déplacer. Les coins gardent les proportions ; Maj les libère. Nouveau clic ou Alt+clic : sélectionner ce qui est dessous.",
  fontFailed: "Impossible de charger la police {fonts}. Une police similaire est affichée pendant la modification.",
  matchCase: "Respecter la casse", wholeWord: "Mot entier", reviewMatches: "Vérifier les résultats", acceptMatch: "Remplacer ce résultat", acceptAll: "Tout accepter", skipAll: "Tout ignorer", replaceCount: "Remplacer {count}", showMoreMatches: "Afficher plus de résultats",
  linkSize: "Lier largeur et hauteur", restoreProportions: "Rétablir les proportions",
  copyImageBlocked: "Une image d'origine du PDF ne peut pas encore être copiée : l'éditeur peut seulement la déplacer, la remplacer ou la supprimer. Pour la répéter, insérez-la depuis un fichier.",
  copyAnnotationBlocked: "Les annotations d'origine du PDF ne peuvent pas être copiées. Créez-en une avec les outils d'annotation.",
  dropImage: "Il n'est pas encore possible de déposer une image sur la page. Utilisez Image pour en insérer une, ou sélectionnez une image du PDF et choisissez de la remplacer.",
  dropPdf: "Un PDF ne peut pas être déposé sur la page. Importez-le depuis le panneau Pages pour ajouter ses pages.",
  dropOther: "{name} n'a pas été ajouté : l'éditeur accepte seulement les images ({formats}) et les fichiers PDF, depuis leurs boutons.",
  imageUnreadable: "Impossible d'utiliser {name} comme image : {reason}",
};

const de: HandlingLabels = {
  textEditHint: "Schreibe direkt auf die Seite. Enter: Zeilenumbruch. Tab / Umschalt+Tab: nächster oder vorheriger Absatz. Strg+Enter oder Klick außerhalb: übernehmen. Esc: abbrechen.",
  objectHint: "Zum Verschieben ziehen. Ecken behalten die Proportionen, mit Umschalt frei. Erneuter Klick oder Alt+Klick: Darunterliegendes auswählen.",
  fontFailed: "Die Schriftart {fonts} konnte nicht geladen werden. Beim Bearbeiten wird eine ähnliche angezeigt.",
  matchCase: "Groß-/Kleinschreibung beachten", wholeWord: "Ganzes Wort", reviewMatches: "Treffer prüfen", acceptMatch: "Diesen Treffer ersetzen", acceptAll: "Alle annehmen", skipAll: "Alle überspringen", replaceCount: "{count} ersetzen", showMoreMatches: "Weitere Treffer anzeigen",
  linkSize: "Breite und Höhe koppeln", restoreProportions: "Proportionen wiederherstellen",
  copyImageBlocked: "Ein Originalbild des PDFs kann noch nicht kopiert werden: Der Editor kann es nur verschieben, ersetzen oder löschen. Füge es aus einer Datei ein, um es zu wiederholen.",
  copyAnnotationBlocked: "Die ursprünglichen Anmerkungen des PDFs können nicht kopiert werden. Erstelle eine neue mit den Werkzeugen zum Kommentieren.",
  dropImage: "Bilder können noch nicht durch Ablegen platziert werden. Füge eines mit Bild ein oder wähle ein Bild im PDF aus und ersetze es.",
  dropPdf: "Ein PDF kann nicht auf der Seite abgelegt werden. Importiere es im Bereich Seiten, um seine Seiten hinzuzufügen.",
  dropOther: "{name} wurde nicht hinzugefügt: Der Editor nimmt nur Bilder ({formats}) und PDF-Dateien über ihre Schaltflächen an.",
  imageUnreadable: "{name} konnte nicht als Bild verwendet werden: {reason}",
};

const pt: HandlingLabels = {
  textEditHint: "Escreva na página. Enter: quebra de linha. Tab / Shift+Tab: parágrafo seguinte ou anterior. Ctrl+Enter ou clique fora: aceitar. Esc: cancelar.",
  objectHint: "Arraste para mover. Os cantos mantêm as proporções; com Shift ficam livres. Novo clique ou Alt+clique: selecionar o que está abaixo.",
  fontFailed: "Não foi possível carregar a fonte {fonts}. Durante a edição é mostrada uma semelhante.",
  matchCase: "Diferenciar maiúsculas", wholeWord: "Palavra inteira", reviewMatches: "Rever resultados", acceptMatch: "Substituir este resultado", acceptAll: "Aceitar todos", skipAll: "Ignorar todos", replaceCount: "Substituir {count}", showMoreMatches: "Mostrar mais resultados",
  linkSize: "Vincular largura e altura", restoreProportions: "Restaurar proporções",
  copyImageBlocked: "Ainda não é possível copiar uma imagem original do PDF: o editor só pode movê-la, substituí-la ou eliminá-la. Para repeti-la, insira-a a partir de um arquivo.",
  copyAnnotationBlocked: "As anotações originais do PDF não podem ser copiadas. Crie uma nova com as ferramentas de anotação.",
  dropImage: "Ainda não é possível soltar imagens na página. Use Imagem para inserir uma, ou selecione uma imagem do PDF e substitua-a.",
  dropPdf: "Não é possível soltar um PDF na página. Importe-o no painel Páginas para adicionar suas páginas.",
  dropOther: "{name} não foi adicionado: o editor só aceita imagens ({formats}) e arquivos PDF, pelos respectivos botões.",
  imageUnreadable: "Não foi possível usar {name} como imagem: {reason}",
};

const it: HandlingLabels = {
  textEditHint: "Scrivi sulla pagina. Invio: a capo. Tab / Maiusc+Tab: paragrafo successivo o precedente. Ctrl+Invio o clic all'esterno: conferma. Esc: annulla.",
  objectHint: "Trascina per spostare. Gli angoli mantengono le proporzioni; con Maiusc sono liberi. Un altro clic o Alt+clic: seleziona ciò che sta sotto.",
  fontFailed: "Impossibile caricare il font {fonts}. Durante la modifica ne viene mostrato uno simile.",
  matchCase: "Maiuscole/minuscole", wholeWord: "Parola intera", reviewMatches: "Rivedi i risultati", acceptMatch: "Sostituisci questo risultato", acceptAll: "Accetta tutti", skipAll: "Ignora tutti", replaceCount: "Sostituisci {count}", showMoreMatches: "Mostra altri risultati",
  linkSize: "Collega larghezza e altezza", restoreProportions: "Ripristina proporzioni",
  copyImageBlocked: "Non è ancora possibile copiare un'immagine originale del PDF: l'editor può solo spostarla, sostituirla o eliminarla. Per ripeterla, inseriscila da un file.",
  copyAnnotationBlocked: "Le annotazioni originali del PDF non si possono copiare. Creane una nuova con gli strumenti di annotazione.",
  dropImage: "Non è ancora possibile rilasciare immagini sulla pagina. Usa Immagine per inserirne una, oppure seleziona un'immagine del PDF e sostituiscila.",
  dropPdf: "Non è possibile rilasciare un PDF sulla pagina. Importalo dal pannello Pagine per aggiungere le sue pagine.",
  dropOther: "{name} non è stato aggiunto: l'editor accetta solo immagini ({formats}) e file PDF, dai rispettivi pulsanti.",
  imageUnreadable: "Impossibile usare {name} come immagine: {reason}",
};

const zh: HandlingLabels = {
  textEditHint: "直接在页面上输入。Enter：换行。Tab / Shift+Tab：下一段或上一段。Ctrl+Enter 或点击外部：确认。Esc：取消。",
  objectHint: "拖动以移动。拖动角点保持比例，按住 Shift 可自由调整。再次点击或 Alt+点击：选择下方的对象。",
  fontFailed: "无法加载字体 {fonts}。编辑时将显示相似的字体。",
  matchCase: "区分大小写", wholeWord: "全字匹配", reviewMatches: "检查结果", acceptMatch: "替换此结果", acceptAll: "全部接受", skipAll: "全部跳过", replaceCount: "替换 {count} 处", showMoreMatches: "显示更多结果",
  linkSize: "关联宽度和高度", restoreProportions: "恢复比例",
  copyImageBlocked: "暂时无法复制 PDF 中的原始图片：编辑器只能移动、替换或删除它。如需重复使用，请从文件插入。",
  copyAnnotationBlocked: "无法复制 PDF 中的原始注释。请使用注释工具新建一个。",
  dropImage: "暂时无法通过拖放来放置图片。请使用“图片”工具插入，或选择 PDF 中的图片进行替换。",
  dropPdf: "无法将 PDF 拖放到页面上。请在页面面板中导入 PDF 以添加其页面。",
  dropOther: "未添加 {name}：编辑器只能通过相应按钮接受图片（{formats}）和 PDF 文件。",
  imageUnreadable: "无法将 {name} 用作图片：{reason}",
};

const ja: HandlingLabels = {
  textEditHint: "ページに直接入力します。Enter：改行。Tab / Shift+Tab：次または前の段落。Ctrl+Enter または外側をクリック：確定。Esc：キャンセル。",
  objectHint: "ドラッグで移動します。角は縦横比を保ち、Shift で自由に変更できます。もう一度クリックまたは Alt+クリック：下にあるものを選択。",
  fontFailed: "フォント {fonts} を読み込めませんでした。編集中は似たフォントで表示します。",
  matchCase: "大文字と小文字を区別", wholeWord: "単語全体", reviewMatches: "結果を確認", acceptMatch: "この結果を置換", acceptAll: "すべて適用", skipAll: "すべてスキップ", replaceCount: "{count} 件を置換", showMoreMatches: "結果をさらに表示",
  linkSize: "幅と高さを連動", restoreProportions: "縦横比を元に戻す",
  copyImageBlocked: "PDF の元の画像はまだコピーできません。エディターでできるのは移動、置換、削除だけです。繰り返し使うにはファイルから挿入してください。",
  copyAnnotationBlocked: "PDF の元の注釈はコピーできません。注釈ツールで新しく作成してください。",
  dropImage: "画像のドロップによる配置にはまだ対応していません。画像ツールで挿入するか、PDF の画像を選択して置換してください。",
  dropPdf: "PDF をページにドロップすることはできません。ページパネルから読み込んでページを追加してください。",
  dropOther: "{name} は追加されませんでした。エディターで使えるのは、各ボタンから選んだ画像（{formats}）と PDF ファイルだけです。",
  imageUnreadable: "{name} を画像として使用できませんでした：{reason}",
};

const ko: HandlingLabels = {
  textEditHint: "페이지에 바로 입력하세요. Enter: 줄 바꿈. Tab / Shift+Tab: 다음 또는 이전 단락. Ctrl+Enter 또는 바깥쪽 클릭: 적용. Esc: 취소.",
  objectHint: "드래그하여 이동합니다. 모서리는 비율을 유지하며 Shift를 누르면 자유롭게 조절됩니다. 다시 클릭하거나 Alt+클릭: 아래 개체 선택.",
  fontFailed: "글꼴 {fonts}을(를) 불러올 수 없습니다. 편집하는 동안 비슷한 글꼴로 표시됩니다.",
  matchCase: "대소문자 구분", wholeWord: "단어 단위로", reviewMatches: "결과 검토", acceptMatch: "이 결과 바꾸기", acceptAll: "모두 적용", skipAll: "모두 건너뛰기", replaceCount: "{count}개 바꾸기", showMoreMatches: "결과 더 보기",
  linkSize: "너비와 높이 연결", restoreProportions: "비율 복원",
  copyImageBlocked: "PDF의 원본 이미지는 아직 복사할 수 없습니다. 편집기에서는 이동, 바꾸기, 삭제만 가능합니다. 반복해서 사용하려면 파일에서 삽입하세요.",
  copyAnnotationBlocked: "PDF의 원본 주석은 복사할 수 없습니다. 주석 도구로 새로 만드세요.",
  dropImage: "아직 이미지를 끌어다 놓아 배치할 수 없습니다. 이미지 도구로 삽입하거나 PDF의 이미지를 선택해 바꾸세요.",
  dropPdf: "PDF를 페이지에 끌어다 놓을 수 없습니다. 페이지 패널에서 가져와 페이지를 추가하세요.",
  dropOther: "{name}을(를) 추가하지 않았습니다. 편집기는 해당 버튼으로 선택한 이미지({formats})와 PDF 파일만 받습니다.",
  imageUnreadable: "{name}을(를) 이미지로 사용할 수 없습니다: {reason}",
};

const ru: HandlingLabels = {
  textEditHint: "Пишите прямо на странице. Enter: новая строка. Tab / Shift+Tab: следующий или предыдущий абзац. Ctrl+Enter или щелчок снаружи: принять. Esc: отменить.",
  objectHint: "Перетащите, чтобы переместить. Углы сохраняют пропорции, Shift снимает ограничение. Повторный щелчок или Alt+щелчок: выбрать то, что ниже.",
  fontFailed: "Не удалось загрузить шрифт {fonts}. Во время правки показан похожий.",
  matchCase: "Учитывать регистр", wholeWord: "Слово целиком", reviewMatches: "Проверить результаты", acceptMatch: "Заменить этот результат", acceptAll: "Принять все", skipAll: "Пропустить все", replaceCount: "Заменить {count}", showMoreMatches: "Показать ещё результаты",
  linkSize: "Связать ширину и высоту", restoreProportions: "Восстановить пропорции",
  copyImageBlocked: "Исходное изображение PDF пока нельзя скопировать: редактор может только переместить, заменить или удалить его. Чтобы повторить его, вставьте изображение из файла.",
  copyAnnotationBlocked: "Исходные аннотации PDF нельзя скопировать. Создайте новую с помощью инструментов аннотирования.",
  dropImage: "Пока нельзя разместить изображение перетаскиванием. Вставьте его инструментом «Изображение» или выберите изображение в PDF и замените его.",
  dropPdf: "PDF нельзя перетащить на страницу. Импортируйте его на панели страниц, чтобы добавить его страницы.",
  dropOther: "Файл {name} не добавлен: редактор принимает только изображения ({formats}) и файлы PDF через соответствующие кнопки.",
  imageUnreadable: "Не удалось использовать {name} как изображение: {reason}",
};

export const handlingLabels: Record<Language, HandlingLabels> = { en, es, fr, de, pt, it, zh, ja, ko, ru };
