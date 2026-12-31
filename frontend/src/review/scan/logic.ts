export type Point = [number, number];
export type ScanMode = "auto" | "color" | "bw" | "photo";
export type PlannedPhoto = {
  file: string; name: string; error?: string;
  corners: Point[]; confidence: number; found: boolean; mode: Exclude<ScanMode, "auto">; rotation: number;
  width: number; height: number; needs_review: boolean; only_first_image?: boolean; before?: string; after?: string;
};
export type ScanPlan = { photos: PlannedPhoto[]; text: { wanted: boolean; available: boolean; reason: string } };
/** What the person changed. Everything else stays as the engine proposed it. */
export type Correction = { corners?: Point[]; rotation?: number; mode?: ScanMode; exclude?: boolean };
export type Settled = { corners: Point[]; rotation: number; mode: Exclude<ScanMode, "auto"> };

export const FULL: Point[] = [[0, 0], [1, 0], [1, 1], [0, 1]];
const MARGIN = 0.02;

export function settle(photo: PlannedPhoto, correction: Correction | undefined, general: ScanMode): Settled {
  const wanted = correction?.mode ?? general;
  const mode = wanted === "auto" ? photo.mode : wanted;
  // An untouched photo is the whole photo, unless the person drew the corners.
  return { mode, rotation: correction?.rotation ?? photo.rotation, corners: correction?.corners ?? (mode === "photo" ? FULL : photo.corners) };
}

/** Identifies what a preview shows, to know when it is out of date. */
export function signature(value: Settled): string {
  return JSON.stringify([value.mode, value.rotation, value.corners]);
}

export function isFull(corners: Point[]): boolean {
  return corners.every(([x, y], index) => Math.abs(x - FULL[index][0]) < 0.004 && Math.abs(y - FULL[index][1]) < 0.004);
}

/** Moves a corner inside the photo. Returns the same corners if the sheet would be folded. */
export function moveCorner(corners: Point[], index: number, to: Point): Point[] {
  const limit = (value: number) => Math.round(Math.max(0, Math.min(1, value)) * 1e5) / 1e5;
  const next = corners.map((corner, position) => position === index ? [limit(to[0]), limit(to[1])] as Point : corner);
  const convex = next.every((corner, position) => {
    const second = next[(position + 1) % 4], third = next[(position + 2) % 4];
    return (second[0] - corner[0]) * (third[1] - second[1]) - (second[1] - corner[1]) * (third[0] - second[0]) > MARGIN * MARGIN;
  });
  return convex ? next : corners;
}

/** Keeps the order chosen here and adds what is new. If the list of files itself was sorted, that order is used. */
export function mergeOrder(order: string[], files: string[]): string[] {
  const kept = order.filter((path) => files.includes(path));
  const added = files.filter((path) => !order.includes(path));
  return added.length || kept.length !== order.length ? [...kept, ...added] : files;
}

export function scanParameters(files: string[], order: string[], photos: Record<string, PlannedPhoto>, corrections: Record<string, Correction>, general: ScanMode) {
  return {
    order: order.some((path, index) => path !== files[index]) ? order : [],
    photos: order.filter((path) => photos[path]).map((path) => photos[path].error || corrections[path]?.exclude
      ? { file: path, exclude: true }
      : { file: path, ...settle(photos[path], corrections[path], general) }),
  };
}
