import type { BatchCopy } from "../copy";

export const korean: BatchCopy = {
  files: (count) => `파일 ${count}개`,
  listLabel: "선택한 파일", addFiles: "파일 추가", addFolder: "폴더 추가", chooseFolder: "폴더 선택", clear: "목록 비우기",
  sort: "이름순 정렬", remove: (name) => `${name} 제거`, up: (name) => `${name} 위로 이동`, down: (name) => `${name} 아래로 이동`,
  dropMore: "파일이나 폴더를 여기에 더 끌어다 놓아 추가하세요.",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "파일이 하나의 파일로 저장됩니다." : `파일 ${count}개를 이 순서대로 하나로 합칩니다.`
    : count === 1 ? "파일 1개를 처리합니다." : `파일 ${count}개를 각각 처리합니다. 하나가 실패해도 나머지는 계속됩니다.`,
  needMore: (minimum) => `계속하려면 파일을 ${minimum}개 이상 추가하세요.`,
  noFilesFound: "선택한 항목에서 사용할 수 있는 파일을 찾지 못했습니다.",
  skipped: (count) => `앱 또는 이 도구에서 열 수 없어 항목 ${count}개를 제외했습니다.`,
  truncated: "폴더에 파일이 너무 많아 앞부분의 파일만 추가했습니다.",
  mixedTitle: "파일 유형이 서로 다릅니다", mixedDescription: "모든 파일을 함께 처리할 수 있는 도구는 없습니다. 계속할 파일을 선택하세요:",
  unsupportedTitle: "일부 파일은 사용할 수 없습니다", unsupportedDescription: "앱에서 열 수 있는 파일로 계속하세요:",
  continueWith: (kind, count) => `${({ pdf: "PDF", image: "이미지", audio: "오디오 파일", video: "동영상", other: "기타 파일" })[kind]} ${count}개로 계속`,
  progress: (done, total) => `${done}/${total}`, progressLabel: "파일별 진행 상황",
  pending: "대기 중", running: "처리 중", completed: "완료", failed: "실패", notProcessed: "처리 안 됨",
  summary: (done, total) => `파일 ${total}개 중 ${done}개 완료`,
  retry: (count) => `완료되지 않은 ${count}개 다시 시도`,
  noOutputs: "파일을 생성하지 않고 끝났습니다.",
  stopped: "작업이 끝나기 전에 중단되었습니다. 다음은 완료된 파일입니다.",
  results: (count) => `결과 ${count}개`,
  groupByFile: "파일마다 폴더 하나", groupByFileHint: "끄면 모든 결과를 한 폴더에 모읍니다.",
  skipDuplicates: "반복되는 이미지 건너뛰기", skipDuplicatesHint: "모든 페이지에 나오는 로고는 한 번만 저장됩니다.",
  minSize: "작은 이미지", minSizeOptions: [[0, "모두 추출"], [32, "아이콘 건너뛰기(32px 미만)"], [100, "작은 이미지 건너뛰기(100px 미만)"], [300, "큰 이미지만(300px 이상)"]],
  dpi: "이미지 품질", dpiOptions: [[100, "화면용 · 가벼운 파일(100 dpi)"], [200, "좋음 · 권장(200 dpi)"], [300, "인쇄용(300 dpi)"], [600, "최고 · 큰 파일(600 dpi)"]],
  compression: "압축 수준", compressionOptions: [["light", "약하게 · 이미지 품질 유지"], ["balanced", "균형 · 권장"], ["strong", "강하게 · 가장 작은 파일"]],
  pageRanges: "특정 페이지(선택 사항)", pageRangesHint: "예: 1-3, 5, 8-. 입력하면 ‘파일당 페이지 수’는 무시됩니다.", pageRangesError: "1-3, 5, 8-처럼 번호와 범위를 쉼표로 구분해 입력하세요.",
};
