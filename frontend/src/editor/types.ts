export type PdfBounds = { x: number; y: number; width: number; height: number };

/** An annotation that the PDF already had, as inspect_pdf describes it. */
export type PdfAnnotation = {
  xref: number;
  type: string;
  bounds: PdfBounds;
  text: string;
  author: string;
  color: string | null;
  fill: string | null;
  opacity: number;
  stroke_width: number;
  can_edit_color: boolean;
  rects?: PdfBounds[];
  strokes?: Array<Array<[number, number]>>;
  font_size?: number;
};

/** A bookmark without page only groups the ones below it. */
export type PdfBookmark = { title: string; page_id: string | null; level: number };

/** Never part of the document, because the document is stored in local drafts. */
export type PdfEncryption = { user_password: string; owner_password?: string; allow_print: boolean; allow_copy: boolean; allow_modify: boolean };

/** An image that the page draws. Drafts of older versions only have its place. */
export type PdfImageBlock = {
  id: string;
  bounds: PdfBounds;
  xref?: number;
  /** Corners of the complete picture, which the page may show only in part. */
  quad?: Array<[number, number]>;
  opacity?: number;
  tilted?: boolean;
  occurrences?: number;
  blocked_actions?: Record<string, { code: string; message: string }>;
};

export type PdfPageDescriptor = {
  id: string;
  kind: "source" | "blank" | "image";
  source_index?: number;
  source_path?: string;
  asset_path?: string;
  width: number;
  height: number;
  rotation: number;
  crop?: PdfBounds;
  annotations?: PdfAnnotation[];
  image_blocks?: PdfImageBlock[];
  text_blocks?: Array<{
    text: string;
    bounds: PdfBounds;
    font: string;
    font_xref?: number | null;
    ascender?: number | null;
    descender?: number | null;
    size: number;
    color: number;
    paragraph_id?: number;
    origin?: [number, number];
    flags?: number;
    /** Why the engine cannot rewrite this text yet. */
    locked_reason?: string;
    /** Read from the lines of the paragraph. Older engines do not send these three. */
    alignment?: "left" | "center" | "right" | "justify";
    /** Degrees that the whole paragraph is turned, clockwise. */
    rotation?: number;
    script?: "super" | "sub";
  }>;
};

export type PdfObjectType =
  | "text"
  | "edit_text"
  | "image"
  | "signature_visual"
  | "ink"
  | "highlight"
  | "underline"
  | "strikeout"
  | "shape"
  | "note"
  | "link"
  | "redaction"
  | "stamp"
  | "form_field"
  | "edit_image"
  | "edit_annotation";

export type PdfEditorObject = {
  id: string;
  page_id: string;
  type: PdfObjectType;
  bounds: PdfBounds;
  rotation: number;
  z_index: number;
  locked?: boolean;
  style: {
    color?: string;
    fill?: string;
    opacity?: number;
    stroke_width?: number;
    font_size?: number;
    font_name?: string;
    align?: "left" | "center" | "right" | "justify";
    filled?: boolean;
  };
  payload: Record<string, unknown>;
};

export type PdfDocumentOperations = {
  watermark?: string;
  header?: string;
  footer?: string;
  page_numbers?: boolean;
  /** Missing means that the original bookmarks are kept. */
  bookmarks?: PdfBookmark[];
  metadata?: Record<string, string>;
};

export type PdfEditorDocument = {
  pages: PdfPageDescriptor[];
  objects: PdfEditorObject[];
  document_operations: PdfDocumentOperations;
};

export type PdfInspection = {
  path: string;
  name: string;
  size: number;
  fingerprint: string;
  page_count: number;
  fonts: string[];
  image_count: number;
  text_block_count: number;
  pages: PdfPageDescriptor[];
  forms: Array<Record<string, unknown>>;
  signatures: Array<{ field_name: string; page_index: number | null; signed: boolean }>;
  has_xfa: boolean;
  encrypted: boolean;
  metadata: Record<string, string>;
  table_of_contents: Array<[number, string, number]>;
};

export type DocumentEditManifestV1 = {
  schema_version: 1;
  source: { path: string; fingerprint: string };
  pages: PdfPageDescriptor[];
  objects: PdfEditorObject[];
  document_operations: PdfDocumentOperations;
  export_options: {
    optimize: boolean;
    allow_font_fallback?: boolean;
    flatten_annotations: boolean;
    flatten_forms: boolean;
    encryption?: PdfEncryption;
    /** The person accepted that the invalidated signatures are removed. */
    signatures?: "remove";
    post_actions: Array<"images" | "word" | "text" | "embedded_images">;
  };
};

export type EditorHistory = {
  past: PdfEditorDocument[];
  present: PdfEditorDocument;
  future: PdfEditorDocument[];
  /** Key of the last mutation; consecutive changes with the same key undo together. */
  lastKey?: string;
  /** What could be redone before the last mutation, in case it is taken back. */
  replacedFuture?: PdfEditorDocument[];
};
