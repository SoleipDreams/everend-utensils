import type { BatchCopy } from "../copy";

export const japanese: BatchCopy = {
  files: (count) => `${count}件のファイル`,
  listLabel: "選択したファイル", addFiles: "ファイルを追加", addFolder: "フォルダーを追加", chooseFolder: "フォルダーを選択", clear: "一覧を消去",
  sort: "名前順に並べ替え", remove: (name) => `${name}を削除`, up: (name) => `${name}を上へ移動`, down: (name) => `${name}を下へ移動`,
  dropMore: "ファイルやフォルダーをここにドロップすると追加できます。",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "ファイルは1つのファイルとして保存されます。" : `${count}件のファイルをこの順番で1つにまとめます。`
    : count === 1 ? "1件のファイルを処理します。" : `${count}件のファイルを個別に処理します。1件が失敗しても、残りは続行します。`,
  needMore: (minimum) => `続行するには、ファイルを${minimum}件以上追加してください。`,
  noFilesFound: "選択した項目に使用できるファイルがありませんでした。",
  skipped: (count) => `アプリまたはこのツールで開けないため、${count}件の項目を除外しました。`,
  truncated: "フォルダー内のファイルが多すぎるため、先頭のファイルのみ追加しました。",
  mixedTitle: "ファイルの種類が異なります", mixedDescription: "すべてをまとめて扱えるツールはありません。続行するファイルを選んでください：",
  unsupportedTitle: "使用できないファイルがあります", unsupportedDescription: "アプリで開けるファイルで続行してください：",
  continueWith: (kind, count) => `${count}件の${({ pdf: "PDF", image: "画像", audio: "音声ファイル", video: "動画", other: "その他のファイル" })[kind]}で続行`,
  progress: (done, total) => `${done}/${total}`, progressLabel: "ファイルごとの進行状況",
  pending: "待機中", running: "処理中", completed: "完了", failed: "失敗", notProcessed: "未処理",
  summary: (done, total) => `${total}件中${done}件のファイルが完了`,
  retry: (count) => `未完了の${count}件を再試行`,
  noOutputs: "ファイルを生成せずに終了しました。",
  stopped: "処理が完了前に停止しました。以下は完了したファイルです。",
  results: (count) => `${count}件の結果`,
  groupByFile: "ファイルごとにフォルダーを作成", groupByFileHint: "オフにすると、すべての結果を1つのフォルダーにまとめます。",
  skipDuplicates: "重複する画像をスキップ", skipDuplicatesHint: "全ページに表示されるロゴは1回だけ保存されます。",
  minSize: "小さい画像", minSizeOptions: [[0, "すべて抽出"], [32, "アイコンをスキップ（32 px未満）"], [100, "小さい画像をスキップ（100 px未満）"], [300, "大きい画像のみ（300 px以上）"]],
  dpi: "画質", dpiOptions: [[100, "画面用 · 軽いファイル（100 dpi）"], [200, "高画質 · おすすめ（200 dpi）"], [300, "印刷用（300 dpi）"], [600, "最高 · 大きいファイル（600 dpi）"]],
  compression: "圧縮レベル", compressionOptions: [["light", "弱 · 画質を維持"], ["balanced", "バランス · おすすめ"], ["strong", "強 · ファイルを最小化"]],
  pageRanges: "特定のページ（任意）", pageRangesHint: "例：1-3, 5, 8-。入力すると「ファイルあたりのページ数」は無視されます。", pageRangesError: "1-3, 5, 8- のように、番号と範囲をカンマで区切って入力してください。",
};
