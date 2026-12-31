import type { TextRun } from "./textEdits";

/** Where each node of the editable text starts and ends, counted in characters. */
type Places = Map<Node, [number, number]>;

/** Read what the browser left in the editable text. Each fragment keeps the style of the run it comes from. */
export function readText(root: HTMLElement | null, styles: TextRun[]): { text: string; runs: TextRun[]; places: Places } {
  const runs: TextRun[] = [];
  const places: Places = new Map();
  let length = 0;
  const push = (run: TextRun) => { runs.push(run); length += run.text.length; };
  const adjacentStyle = (node: Node, inherited: TextRun): TextRun => {
    for (const direction of ["previousSibling", "nextSibling"] as const) {
      let sibling = node[direction];
      while (sibling) {
        if (sibling instanceof HTMLElement) {
          const candidates = [sibling, ...Array.from(sibling.querySelectorAll<HTMLElement>("[data-run]"))].filter((element) => element.dataset.run !== undefined);
          const nearest = direction === "previousSibling" ? candidates[candidates.length - 1] : candidates[0];
          if (nearest) return styles[Number(nearest.dataset.run)] || inherited;
        }
        sibling = sibling[direction];
      }
    }
    return inherited;
  };
  const visit = (node: Node, inherited: TextRun) => {
    const start = length;
    if (node.nodeType === Node.TEXT_NODE) {
      const style = node.parentNode === root ? adjacentStyle(node, inherited) : inherited;
      if (node.textContent) push({ ...style, text: node.textContent });
    } else if (node instanceof HTMLElement) {
      const index = node.dataset.run;
      const style = index !== undefined ? (styles[Number(index)] || inherited) : node.parentNode === root ? adjacentStyle(node, inherited) : inherited;
      if (node.tagName === "BR") push({ ...style, text: "\n" });
      else {
        if (node !== root && /^(DIV|P)$/.test(node.tagName) && runs.length && !runs[runs.length - 1].text.endsWith("\n")) push({ ...style, text: "\n" });
        node.childNodes.forEach((child) => visit(child, style));
      }
    }
    places.set(node, [start, length]);
  };
  if (root) visit(root, styles[0] || { text: "" });
  // The last break only gives height to an empty line, and the text has no such break.
  let last: Node | null | undefined = root;
  while (last?.lastChild) last = last.lastChild;
  if (last?.nodeName === "BR") runs.pop();
  return { text: runs.map((run) => run.text).join(""), runs, places };
}

/** Characters before a point of the selection. */
export function offsetOf(places: Places, node: Node, offset: number): number {
  const [start, end] = places.get(node) || [0, 0];
  if (node.nodeType === Node.TEXT_NODE) return start + offset;
  const child = node.childNodes[offset];
  return child ? places.get(child)?.[0] ?? start : end;
}

/** The opposite of `offsetOf`, for text that has just been drawn. */
export function textPosition(root: HTMLElement, offset: number): { node: Node; offset: number } {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let left = offset;
  let last: Node | null = null;
  while (walker.nextNode()) {
    last = walker.currentNode;
    const { length } = last.textContent || "";
    if (left <= length) return { node: last, offset: left };
    left -= length;
  }
  return last ? { node: last, offset: last.textContent!.length } : { node: root, offset: 0 };
}
