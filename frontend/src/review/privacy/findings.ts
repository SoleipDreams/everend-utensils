export const CATEGORIES = ["dni", "ruc", "other_id", "email", "phone", "bank_account", "card", "birth_date", "address", "custom", "unread"] as const;
export type Category = typeof CATEGORIES[number];

/** Left, top, width and height, as parts of the page from 0 to 1. */
export type Area = [number, number, number, number];

export type Finding = {
  id: string;
  /** Findings with the same value in a file share it. */
  group: string;
  category: Category;
  confidence: "sure" | "possible";
  page: number | null;
  place: "text" | "scan" | "picture" | "field" | "note" | "link" | "document";
  text: string;
  before: string;
  after: string;
  areas: Area[];
};

export type FilePlan = {
  input: string;
  error: string | null;
  findings: Finding[];
  scanned_pages?: number[];
  unread_pages?: number[];
  unread_reason?: string;
  unclear_pages?: number[];
  attachments?: number;
  hidden_layers?: boolean;
  signatures?: number;
  missing_words?: number[];
};

export type PrivacyPlan = { files: FilePlan[] };

export type ValueGroup = { key: string; category: Category; sure: boolean; items: Finding[] };

/** The values of a file by category. Each one gathers every place where it appears. */
export function groupFindings(findings: Finding[]): Array<{ category: Category; values: ValueGroup[] }> {
  const groups = new Map<string, ValueGroup>();
  for (const finding of findings) {
    const group = groups.get(finding.group);
    if (group) group.items.push(finding);
    else groups.set(finding.group, { key: finding.group, category: finding.category, sure: finding.confidence === "sure", items: [finding] });
  }
  return CATEGORIES.map((category) => ({ category, values: [...groups.values()].filter((group) => group.category === category) })).filter((entry) => entry.values.length > 0);
}

/** Only what is sure starts ticked. What the person changes prevails. */
export function isChosen(finding: Finding, changes: ReadonlyMap<string, boolean>): boolean {
  return changes.get(finding.id) ?? finding.confidence === "sure";
}

export function chosenState(items: Finding[], changes: ReadonlyMap<string, boolean>): "all" | "some" | "none" {
  const count = items.filter((item) => isChosen(item, changes)).length;
  return count === 0 ? "none" : count === items.length ? "all" : "some";
}

/** "1, 2, 3, 7" as "1-3, 7". */
export function pageList(pages: number[]): string {
  const parts: string[] = [];
  for (let index = 0; index < pages.length; index += 1) {
    const first = pages[index];
    while (pages[index + 1] === pages[index] + 1) index += 1;
    parts.push(first === pages[index] ? String(first) : `${first}-${pages[index]}`);
  }
  return parts.length > 12 ? `${parts.slice(0, 12).join(", ")}…` : parts.join(", ");
}
