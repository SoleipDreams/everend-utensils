import type { BatchCopy } from "../copy";

const rules = new Intl.PluralRules("pt");
const plural = (count: number, one: string, other: string) => rules.select(count) === "one" ? one : other;

export const portuguese: BatchCopy = {
  files: (count) => `${count} ${plural(count, "arquivo", "arquivos")}`,
  listLabel: "Arquivos selecionados", addFiles: "Adicionar arquivos", addFolder: "Adicionar pasta", chooseFolder: "Escolher pasta", clear: "Limpar lista",
  sort: "Ordenar por nome", remove: (name) => `Remover ${name}`, up: (name) => `Mover ${name} para cima`, down: (name) => `Mover ${name} para baixo`,
  dropMore: "Arraste mais arquivos ou pastas para cá para adicioná-los.",
  plan: (mode, count) => mode === "combine"
    ? count === 1 ? "O arquivo será salvo como um único arquivo." : `Os ${count} arquivos serão unidos em um só, nesta ordem.`
    : count === 1 ? "1 arquivo será processado." : `${count} ${plural(count, "arquivo será processado", "arquivos serão processados separadamente")}. Se um falhar, os outros continuam.`,
  needMore: (minimum) => `Adicione pelo menos ${minimum} ${plural(minimum, "arquivo", "arquivos")} para continuar.`,
  noFilesFound: "Nenhum arquivo utilizável foi encontrado nessa seleção.",
  skipped: (count) => `${count} ${plural(count, "item foi ignorado", "itens foram ignorados")} porque o app ou esta ferramenta não consegue ${plural(count, "abri-lo", "abri-los")}.`,
  truncated: "A pasta tem arquivos demais, então só os primeiros foram adicionados.",
  mixedTitle: "Esses arquivos são de tipos diferentes", mixedDescription: "Nenhuma ferramenta consegue trabalhar com todos juntos. Escolha com quais continuar:",
  unsupportedTitle: "Alguns arquivos não podem ser usados", unsupportedDescription: "Continue com os que o app consegue abrir:",
  continueWith: (kind, count) => `Continuar com ${count} ${({ pdf: plural(count, "PDF", "PDFs"), image: plural(count, "imagem", "imagens"), audio: plural(count, "áudio", "áudios"), video: plural(count, "vídeo", "vídeos"), other: plural(count, "outro arquivo", "outros arquivos") })[kind]}`,
  progress: (done, total) => `${done} de ${total}`, progressLabel: "Progresso por arquivo",
  pending: "Aguardando", running: "Processando", completed: "Pronto", failed: "Com erro", notProcessed: "Não processado",
  summary: (done, total) => `${done} de ${total} arquivos concluídos`,
  retry: (count) => count === 1 ? "Tentar novamente o que não terminou" : `Tentar novamente os ${count} que não terminaram`,
  noOutputs: "Concluído sem gerar arquivos.",
  stopped: "O processo parou antes de terminar. Estes são os arquivos que foram concluídos.",
  results: (count) => `${count} ${plural(count, "resultado", "resultados")}`,
  groupByFile: "Uma pasta por arquivo", groupByFileHint: "Desative para reunir todos os resultados em uma só pasta.",
  skipDuplicates: "Ignorar imagens repetidas", skipDuplicatesHint: "Um logotipo que aparece em todas as páginas é salvo só uma vez.",
  minSize: "Imagens pequenas", minSizeOptions: [[0, "Extrair todas"], [32, "Ignorar ícones (menos de 32 px)"], [100, "Ignorar pequenas (menos de 100 px)"], [300, "Só as grandes (300 px ou mais)"]],
  dpi: "Qualidade da imagem", dpiOptions: [[100, "Tela · arquivos leves (100 dpi)"], [200, "Boa · recomendada (200 dpi)"], [300, "Impressão (300 dpi)"], [600, "Máxima · arquivos grandes (600 dpi)"]],
  compression: "Nível de compressão", compressionOptions: [["light", "Leve · mantém a qualidade das imagens"], ["balanced", "Equilibrada · recomendada"], ["strong", "Forte · menor arquivo"]],
  pageRanges: "Páginas específicas (opcional)", pageRangesHint: "Por exemplo: 1-3, 5, 8-. Se você preencher, “Páginas por arquivo” é ignorado.", pageRangesError: "Use números e intervalos separados por vírgulas, como 1-3, 5, 8-.",
};
