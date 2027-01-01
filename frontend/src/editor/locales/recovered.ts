import type { Language } from "../../i18n";

/** The notice shown when a PDF is opened together with the changes that were saved for it. */
const en = {
  recovered: "We recovered your changes from {date}. The original PDF has not changed.",
  recoveredUndated: "We recovered your earlier changes. The original PDF has not changed.",
  recoveredContinue: "Continue",
  recoveredOriginal: "Start from the original",
  recoveredAway: "You are seeing the original. Your earlier changes are kept until you save or export.",
  recoveredBack: "Return to my changes",
};

export type RecoveredLabels = typeof en;

const es: RecoveredLabels = {
  recovered: "Recuperamos tus cambios del {date}. El PDF original no ha cambiado.",
  recoveredUndated: "Recuperamos tus cambios anteriores. El PDF original no ha cambiado.",
  recoveredContinue: "Continuar",
  recoveredOriginal: "Empezar desde el original",
  recoveredAway: "Estás viendo el original. Tus cambios anteriores se conservan hasta que guardes o exportes.",
  recoveredBack: "Volver a mis cambios",
};

const fr: RecoveredLabels = {
  recovered: "Vos modifications du {date} ont été récupérées. Le PDF original n'a pas changé.",
  recoveredUndated: "Vos modifications précédentes ont été récupérées. Le PDF original n'a pas changé.",
  recoveredContinue: "Continuer",
  recoveredOriginal: "Repartir de l'original",
  recoveredAway: "Vous voyez l'original. Vos modifications précédentes sont conservées jusqu'à l'enregistrement ou l'exportation.",
  recoveredBack: "Revenir à mes modifications",
};

const de: RecoveredLabels = {
  recovered: "Deine Änderungen vom {date} wurden wiederhergestellt. Die Original-PDF ist unverändert.",
  recoveredUndated: "Deine früheren Änderungen wurden wiederhergestellt. Die Original-PDF ist unverändert.",
  recoveredContinue: "Fortfahren",
  recoveredOriginal: "Mit dem Original beginnen",
  recoveredAway: "Du siehst das Original. Deine früheren Änderungen bleiben erhalten, bis du speicherst oder exportierst.",
  recoveredBack: "Zurück zu meinen Änderungen",
};

const pt: RecoveredLabels = {
  recovered: "Recuperámos as suas alterações de {date}. O PDF original não mudou.",
  recoveredUndated: "Recuperámos as suas alterações anteriores. O PDF original não mudou.",
  recoveredContinue: "Continuar",
  recoveredOriginal: "Começar do original",
  recoveredAway: "Está a ver o original. As suas alterações anteriores são mantidas até guardar ou exportar.",
  recoveredBack: "Voltar às minhas alterações",
};

const it: RecoveredLabels = {
  recovered: "Abbiamo recuperato le tue modifiche del {date}. Il PDF originale non è cambiato.",
  recoveredUndated: "Abbiamo recuperato le tue modifiche precedenti. Il PDF originale non è cambiato.",
  recoveredContinue: "Continua",
  recoveredOriginal: "Ricomincia dall'originale",
  recoveredAway: "Stai vedendo l'originale. Le modifiche precedenti restano finché non salvi o esporti.",
  recoveredBack: "Torna alle mie modifiche",
};

const zh: RecoveredLabels = {
  recovered: "已恢复您在 {date} 所做的更改。原始 PDF 没有变化。",
  recoveredUndated: "已恢复您之前的更改。原始 PDF 没有变化。",
  recoveredContinue: "继续",
  recoveredOriginal: "从原始文件开始",
  recoveredAway: "您正在查看原始文件。在保存或导出之前，您之前的更改会一直保留。",
  recoveredBack: "返回我的更改",
};

const ja: RecoveredLabels = {
  recovered: "{date} の変更を復元しました。元の PDF は変わっていません。",
  recoveredUndated: "以前の変更を復元しました。元の PDF は変わっていません。",
  recoveredContinue: "続ける",
  recoveredOriginal: "元の PDF から始める",
  recoveredAway: "元の PDF を表示しています。以前の変更は、保存または書き出しをするまで残ります。",
  recoveredBack: "自分の変更に戻る",
};

const ko: RecoveredLabels = {
  recovered: "{date}에 변경한 내용을 복구했습니다. 원본 PDF는 바뀌지 않았습니다.",
  recoveredUndated: "이전 변경 내용을 복구했습니다. 원본 PDF는 바뀌지 않았습니다.",
  recoveredContinue: "계속",
  recoveredOriginal: "원본에서 시작",
  recoveredAway: "원본을 보고 있습니다. 이전 변경 내용은 저장하거나 내보낼 때까지 유지됩니다.",
  recoveredBack: "내 변경 내용으로 돌아가기",
};

const ru: RecoveredLabels = {
  recovered: "Мы восстановили ваши изменения от {date}. Исходный PDF не изменился.",
  recoveredUndated: "Мы восстановили ваши прежние изменения. Исходный PDF не изменился.",
  recoveredContinue: "Продолжить",
  recoveredOriginal: "Начать с исходного файла",
  recoveredAway: "Вы видите исходный файл. Прежние изменения хранятся, пока вы не сохраните или не экспортируете.",
  recoveredBack: "Вернуться к моим изменениям",
};

export const recoveredLabels: Record<Language, RecoveredLabels> = { en, es, fr, de, pt, it, zh, ja, ko, ru };
