import type { SignatureDetails } from "./signatures/SignatureList";

export type Tool = {
  operation_id: string;
  label: string;
  category: string;
  description: string;
  extensions: string[];
  min_files: number;
  max_files: number | null;
  batch_mode?: "each" | "combine" | "compare" | "single";
  parameters: string[];
  /** The tool first proposes what it would do, and applies only what the person confirms. */
  review?: boolean;
  output_formats?: string[];
  accepts_multiple_urls?: boolean;
  dependency_hint: string | null;
  execution_mode: "batch" | "editor";
  availability?: "available" | "planned";
};

export type ImageFormat = {
  format: string;
  extension: string;
  label: string;
};

export type FileEntry = {
  path: string;
  name: string;
  size_bytes?: number;
  extension: string;
};

export type BatchItem = {
  input: string;
  status: "pending" | "running" | "completed" | "failed";
  output_files: string[];
  error?: string | null;
} & SignatureDetails;

export type Comparison = {
  identical: boolean;
  modified: number;
  added: number;
  removed: number;
  visual_pages: number;
  added_pages: number[];
  removed_pages: number[];
};

export type OutputSettings = {
  output_folder: string;
  create_subfolders: boolean;
};

export type BridgeResponse = {
  protocol_version: number;
  type: string;
  id?: string;
  ok?: boolean;
  reason?: string;
  tools?: Tool[];
  formats?: ImageFormat[];
  output_settings?: OutputSettings;
  preview?: {
    data_uri: string;
    width: number;
    height: number;
  };
  dependencies?: AudioDependency[];
  installable?: boolean;
  message?: string;
  [key: string]: unknown;
};

export type AudioDependency = {
  id: "whisper" | "ffmpeg";
  installed: boolean;
  details: string;
  installable: boolean;
};

export type BridgeEvent = BridgeResponse & {
  value?: number;
  reason?: string;
  output_files?: string[];
  metadata?: { download_errors?: { url: string; message: string }[]; items?: BatchItem[]; failed_count?: number } & SignatureDetails;
  index?: number;
  total?: number;
  file?: string;
  status?: string;
  error?: string | null;
  message?: string;
};

export type EngineDiagnostics = {
  ok: boolean;
  workspaceRoot: string;
  pythonExecutable: string;
  bridgeReady: boolean;
  catalogCount: number;
  audioAvailable: boolean;
  message: string;
};
