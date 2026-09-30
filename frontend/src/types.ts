export type Tool = {
  operation_id: string;
  label: string;
  category: string;
  description: string;
  extensions: string[];
  min_files: number;
  max_files: number | null;
  parameters: string[];
  dependency_hint: string | null;
  execution_mode: "batch" | "editor";
  availability?: "available" | "planned";
};

export type ImageFormat = {
  format: string;
  extension: string;
  label: string;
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
