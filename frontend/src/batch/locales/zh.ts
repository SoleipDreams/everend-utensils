import type { BatchCopy } from "../copy";

export const chinese: BatchCopy = {
  files: (count) => `${count} 个文件`,
  listLabel: "已选文件", addFiles: "添加文件", addFolder: "添加文件夹", chooseFolder: "选择文件夹", clear: "清空列表",
  sort: "按名称排序", remove: (name) => `移除 ${name}`, up: (name) => `上移 ${name}`, down: (name) => `下移 ${name}`,
  dropMore: "将更多文件或文件夹拖到这里即可添加。",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "该文件将保存为单个文件。" : `这 ${count} 个文件将按此顺序合并为一个文件。`
    : count === 1 ? "将处理 1 个文件。" : `将分别处理 ${count} 个文件。如果某个失败，其余会继续。`,
  needMore: (minimum) => `请至少添加 ${minimum} 个文件后继续。`,
  noFilesFound: "所选内容中没有找到可用的文件。",
  skipped: (count) => `已忽略 ${count} 项，因为应用或此工具无法打开。`,
  truncated: "文件夹中的文件过多，因此只添加了前面的部分。",
  mixedTitle: "这些文件的类型不同", mixedDescription: "没有工具能同时处理所有这些文件。请选择要继续处理哪些：",
  unsupportedTitle: "部分文件无法使用", unsupportedDescription: "继续处理应用可以打开的文件：",
  continueWith: (kind, count) => `继续处理 ${count} ${({ pdf: "个 PDF", image: "张图像", audio: "个音频文件", video: "个视频", other: "个其他文件" })[kind]}`,
  progress: (done, total) => `${done}/${total}`, progressLabel: "各文件进度",
  pending: "等待中", running: "处理中", completed: "已完成", failed: "失败", notProcessed: "未处理",
  summary: (done, total) => `已完成 ${done}/${total} 个文件`,
  retry: (count) => `重试 ${count} 个未完成的文件`,
  noOutputs: "已完成，但未生成文件。",
  stopped: "处理在完成前停止了。以下是已完成的文件。",
  results: (count) => `${count} 个结果`,
  groupByFile: "每个文件一个文件夹", groupByFileHint: "关闭后，所有结果将放在同一个文件夹中。",
  skipDuplicates: "跳过重复图像", skipDuplicatesHint: "每一页都出现的徽标只保存一次。",
  minSize: "小图像", minSizeOptions: [[0, "全部提取"], [32, "跳过图标（小于 32 px）"], [100, "跳过小图（小于 100 px）"], [300, "仅大图（300 px 及以上）"]],
  dpi: "图像质量", dpiOptions: [[100, "屏幕 · 文件较小（100 dpi）"], [200, "良好 · 推荐（200 dpi）"], [300, "打印（300 dpi）"], [600, "最高 · 文件较大（600 dpi）"]],
  compression: "压缩级别", compressionOptions: [["light", "轻度 · 保留图像质量"], ["balanced", "均衡 · 推荐"], ["strong", "强力 · 文件最小"]],
  pageRanges: "指定页面（可选）", pageRangesHint: "例如：1-3, 5, 8-。填写后将忽略“每个文件的页数”。", pageRangesError: "请使用以逗号分隔的页码和范围，例如 1-3, 5, 8-。",
};
