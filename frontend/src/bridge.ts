import { invoke } from "@tauri-apps/api/core";
import type { BridgeResponse, EngineDiagnostics, Tool } from "./types";

export type StartupStatus = { supported: boolean; enabled: boolean; explanation?: string | null };

export function createRequestId(command: string): string {
  return `${command}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export async function requestBridge(
  command: string,
  payload: Record<string, unknown> = {},
  id = createRequestId(command),
): Promise<BridgeResponse> {
  return invoke<BridgeResponse>("bridge_request", {
    request: { id, command, ...payload },
  });
}

export async function engineDiagnostics(): Promise<EngineDiagnostics> {
  return invoke<EngineDiagnostics>("engine_diagnostics");
}

export async function getStartupStatus(): Promise<StartupStatus> {
  return invoke<StartupStatus>("get_startup_status");
}

export async function setStartupEnabled(enabled: boolean): Promise<StartupStatus> {
  return invoke<StartupStatus>("set_startup_enabled", { enabled });
}

export async function audioDependencies(): Promise<BridgeResponse> {
  return requestBridge("audio_dependencies");
}

export async function installAudioDependencies(): Promise<BridgeResponse> {
  return requestBridge("install_audio_dependencies");
}

export async function videoDependencies(): Promise<BridgeResponse> {
  return requestBridge("video_dependencies");
}

export async function installVideoDependencies(): Promise<BridgeResponse> {
  return requestBridge("install_video_dependencies");
}

export async function startOperation(
  id: string,
  tool: Tool,
  inputFiles: string[],
  parameters: Record<string, unknown>,
): Promise<BridgeResponse> {
  return invoke<BridgeResponse>("start_operation", {
    request: {
      id,
      command: "run_operation",
      operation_id: tool.operation_id,
      input_files: inputFiles,
      parameters,
    },
  });
}

export async function cancelOperation(requestId: string): Promise<BridgeResponse> {
  return invoke<BridgeResponse>("cancel_operation", { requestId });
}

export async function openPath(path: string): Promise<void> {
  await invoke("open_path", { path });
}

export async function openFile(path: string): Promise<void> {
  await invoke("open_file", { path });
}

export async function authorizePdfPath(path: string): Promise<string> {
  return invoke<string>("authorize_pdf_path", { path });
}

export async function readPdfBytes(path: string): Promise<Uint8Array> {
  const value = await invoke<ArrayBuffer | Uint8Array | number[]>("read_pdf_bytes", { path });
  if (value instanceof Uint8Array) return value;
  if (value instanceof ArrayBuffer) return new Uint8Array(value);
  return new Uint8Array(value);
}

export async function startEditorExport(
  id: string,
  inputFile: string,
  outputFile: string,
  manifest: Record<string, unknown>,
  password: string,
  signature?: Record<string, unknown>,
): Promise<BridgeResponse> {
  return invoke<BridgeResponse>("start_operation", {
    request: {
      id,
      command: "export_pdf_session",
      input_file: inputFile,
      output_file: outputFile,
      manifest,
      password,
      signature,
    },
  });
}

export async function openExternal(url: string): Promise<void> {
  await invoke("open_external", { url });
}
