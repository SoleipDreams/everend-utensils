export type PdfBounds = { x: number; y: number; width: number; height: number };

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
  image_blocks?: Array<{ id: string; bounds: PdfBounds }>;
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
  | "edit_image";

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
  signatures: Array<{ field_name: string; page_index: number; signed: boolean }>;
  has_xfa: boolean;
  encrypted: boolean;
  metadata: Record<string, string>;
  table_of_contents: unknown[];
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
    post_actions: Array<"images" | "word" | "text" | "embedded_images">;
  };
};

export type EditorHistory = {
  past: PdfEditorDocument[];
  present: PdfEditorDocument;
  future: PdfEditorDocument[];
  /** Key of the last mutation; consecutive changes with the same key undo together. */
  lastKey?: string;
};
