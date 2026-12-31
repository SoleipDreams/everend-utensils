mod pasted_images;

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{mpsc, Arc, Mutex};
use std::thread;
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(test)]
use std::io::Read;
#[cfg(test)]
use std::time::Instant;

use serde_json::{json, Value};
use tauri::{
    ipc::Response as IpcResponse,
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::TrayIconBuilder,
    AppHandle, Emitter, Manager, State, WindowEvent,
};

const BRIDGE_TIMEOUT: Duration = Duration::from_secs(300);
const EXPECTED_TOOL_COUNT: usize = 15;

#[derive(Default)]
struct AuthorizedPdfPaths(Mutex<HashSet<PathBuf>>);

#[derive(serde::Serialize)]
struct StartupStatus {
    supported: bool,
    enabled: bool,
    explanation: Option<String>,
}

#[derive(Default)]
struct PersistentBridge(Mutex<Option<PersistentBridgeRuntime>>);

struct PersistentBridgeRuntime {
    child: Child,
    stdin: ChildStdin,
    pending: Arc<Mutex<HashMap<String, mpsc::Sender<Value>>>>,
    root: PathBuf,
    executable: PathBuf,
}

impl Drop for PersistentBridgeRuntime {
    fn drop(&mut self) {
        let _ = self
            .stdin
            .write_all(b"{\"id\":\"tauri-shutdown\",\"command\":\"shutdown\"}\n");
        let _ = self.stdin.flush();
        let _ = self.child.wait();
    }
}

struct BridgeLaunch {
    child: Child,
    root: PathBuf,
    python: PathBuf,
}

#[cfg(test)]
struct BridgeReply {
    value: Value,
    ready: bool,
}

fn workspace_root() -> PathBuf {
    if let Ok(configured_root) = std::env::var("EVEREND_ROOT") {
        let configured_root = PathBuf::from(configured_root);
        if configured_root.join("src\\bridge\\cli.py").exists() {
            return configured_root;
        }
    }
    let current = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    if current.join("src\\bridge\\cli.py").exists() {
        return current;
    }

    let manifest_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(repository_root) = manifest_root.parent() {
        return repository_root.to_path_buf();
    }
    current
}

fn python_executable(root: &Path) -> PathBuf {
    let virtualenv = root.join(".venv\\Scripts\\python.exe");
    if virtualenv.exists() {
        virtualenv
    } else {
        PathBuf::from("python")
    }
}

fn packaged_bridge_executable() -> Option<PathBuf> {
    // En desarrollo se usa el entorno virtual: arranca más rápido y refleja
    // inmediatamente los cambios del motor. Los binarios publicados siguen
    // usando el sidecar incluido en el instalador.
    #[cfg(debug_assertions)]
    return None;

    #[cfg(not(debug_assertions))]
    {
        let executable_dir = std::env::current_exe().ok()?.parent()?.to_path_buf();
        let candidates = [
            executable_dir.join("bridge").join("everend-bridge.exe"),
            executable_dir.join("everend-bridge.exe"),
            executable_dir.join("everend-bridge-x86_64-pc-windows-msvc.exe"),
            executable_dir.join("everend-bridge"),
        ];
        candidates.into_iter().find(|candidate| candidate.is_file())
    }
}

fn spawn_bridge() -> Result<BridgeLaunch, String> {
    let packaged_bridge = packaged_bridge_executable();
    let root = packaged_bridge
        .as_ref()
        .and_then(|path| path.parent())
        .map(Path::to_path_buf)
        .unwrap_or_else(workspace_root);
    let executable = packaged_bridge
        .clone()
        .unwrap_or_else(|| python_executable(&root));
    let mut command = Command::new(&executable);
    if packaged_bridge.is_none() {
        command.args(["-m", "src.bridge.cli"]);
    }
    #[cfg(windows)]
    command.creation_flags(0x08000000); // CREATE_NO_WINDOW; mantiene stdout para JSONL.
    let child = command
        .current_dir(&root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|error| {
            format!(
                "No se pudo iniciar el puente Python ({}) desde {}: {error}",
                executable.display(),
                root.display()
            )
        })?;
    Ok(BridgeLaunch {
        child,
        root,
        python: executable,
    })
}

fn emit_event(app: &AppHandle, value: Value) {
    let _ = app.emit("bridge-event", value);
}

fn spawn_persistent_bridge(app: &AppHandle) -> Result<PersistentBridgeRuntime, String> {
    let BridgeLaunch {
        mut child,
        root,
        python,
    } = spawn_bridge()?;
    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| "El puente no abrio stdin".to_string())?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "El puente no abrio stdout".to_string())?;
    let stderr = child.stderr.take();
    let pending = Arc::new(Mutex::new(HashMap::<String, mpsc::Sender<Value>>::new()));
    let reader_pending = pending.clone();
    let reader_app = app.clone();
    let (ready_sender, ready_receiver) = mpsc::channel::<Result<(), String>>();

    thread::spawn(move || {
        let mut ready_sender = Some(ready_sender);
        for line in BufReader::new(stdout).lines() {
            let value = match line.map_err(|error| error.to_string()).and_then(|line| {
                serde_json::from_str::<Value>(&line).map_err(|error| error.to_string())
            }) {
                Ok(value) => value,
                Err(error) => {
                    if let Some(sender) = ready_sender.take() {
                        let _ = sender.send(Err(format!("Respuesta invalida del puente: {error}")));
                    }
                    emit_event(
                        &reader_app,
                        json!({"id": "bridge", "type": "error", "ok": false, "reason": format!("Respuesta invalida del puente: {error}")}),
                    );
                    break;
                }
            };
            if value.get("type").and_then(Value::as_str) == Some("ready") {
                if let Some(sender) = ready_sender.take() {
                    let _ = sender.send(Ok(()));
                }
                continue;
            }
            emit_event(&reader_app, value.clone());
            let is_final = matches!(
                value.get("type").and_then(Value::as_str),
                Some("result" | "error" | "cancel_requested")
            );
            if !is_final {
                continue;
            }
            if let Some(identifier) = value.get("id").and_then(Value::as_str) {
                if let Ok(mut requests) = reader_pending.lock() {
                    if let Some(sender) = requests.remove(identifier) {
                        let _ = sender.send(value);
                    }
                }
            }
        }
        if let Ok(mut requests) = reader_pending.lock() {
            for (_, sender) in requests.drain() {
                let _ = sender.send(json!({"type": "error", "ok": false, "reason": "El puente termino inesperadamente."}));
            }
        }
    });
    stream_operation_stderr(app.clone(), "bridge".to_string(), stderr);

    ready_receiver
        .recv_timeout(BRIDGE_TIMEOUT)
        .map_err(|_| "El puente no confirmo el inicio dentro del tiempo esperado.".to_string())??;
    Ok(PersistentBridgeRuntime {
        child,
        stdin,
        pending,
        root,
        executable: python,
    })
}

fn ensure_persistent_bridge<'a>(
    app: &AppHandle,
    runtime: &'a mut Option<PersistentBridgeRuntime>,
) -> Result<&'a mut PersistentBridgeRuntime, String> {
    let stopped = runtime
        .as_mut()
        .map(|bridge| bridge.child.try_wait().ok().flatten().is_some())
        .unwrap_or(true);
    if stopped {
        *runtime = Some(spawn_persistent_bridge(app)?);
    }
    runtime
        .as_mut()
        .ok_or_else(|| "No se pudo iniciar el puente.".to_string())
}

fn write_persistent_request(
    runtime: &mut PersistentBridgeRuntime,
    request: &Value,
) -> Result<(), String> {
    let request_line = serde_json::to_string(request).map_err(|error| error.to_string())?;
    runtime
        .stdin
        .write_all(format!("{request_line}\n").as_bytes())
        .and_then(|_| runtime.stdin.flush())
        .map_err(|error| format!("No se pudo enviar la solicitud al puente: {error}"))
}

fn persistent_request(
    app: &AppHandle,
    state: &State<'_, PersistentBridge>,
    request: Value,
) -> Result<(Value, PathBuf, PathBuf), String> {
    let identifier = request
        .get("id")
        .and_then(Value::as_str)
        .ok_or_else(|| "La solicitud necesita un id.".to_string())?
        .to_string();
    let (sender, receiver) = mpsc::channel();
    let (root, executable, pending) = {
        let mut holder = state
            .0
            .lock()
            .map_err(|_| "No se pudo bloquear el puente persistente".to_string())?;
        let runtime = ensure_persistent_bridge(app, &mut holder)?;
        runtime
            .pending
            .lock()
            .map_err(|_| "No se pudo registrar la solicitud".to_string())?
            .insert(identifier.clone(), sender);
        if let Err(error) = write_persistent_request(runtime, &request) {
            if let Ok(mut pending) = runtime.pending.lock() {
                pending.remove(&identifier);
            }
            return Err(error);
        }
        (
            runtime.root.clone(),
            runtime.executable.clone(),
            runtime.pending.clone(),
        )
    };
    let response = receiver.recv_timeout(BRIDGE_TIMEOUT).map_err(|_| {
        if let Ok(mut requests) = pending.lock() {
            requests.remove(&identifier);
        }
        format!(
            "El puente no respondio en {} segundos.",
            BRIDGE_TIMEOUT.as_secs()
        )
    })?;
    Ok((response, root, executable))
}

#[cfg(test)]
fn collect_stderr(stderr: Option<std::process::ChildStderr>) -> thread::JoinHandle<String> {
    thread::spawn(move || {
        let mut output = String::new();
        if let Some(mut stderr) = stderr {
            let _ = stderr.read_to_string(&mut output);
        }
        output
    })
}

fn stream_operation_stderr(
    app: AppHandle,
    request_id: String,
    stderr: Option<std::process::ChildStderr>,
) -> thread::JoinHandle<String> {
    thread::spawn(move || {
        let mut tail = String::new();
        if let Some(stderr) = stderr {
            for line in BufReader::new(stderr).lines() {
                match line {
                    Ok(line) => {
                        if line.trim().is_empty() {
                            continue;
                        }
                        if tail.len() < 8_000 {
                            tail.push_str(&line);
                            tail.push('\n');
                        }
                        emit_event(
                            &app,
                            json!({"id": request_id, "type": "console", "ok": true, "message": line}),
                        );
                    }
                    Err(error) => {
                        tail.push_str(&format!("No se pudo leer stderr: {error}\n"));
                        break;
                    }
                }
            }
        }
        tail
    })
}

#[cfg(test)]
fn bridge_error(status: std::process::ExitStatus, stderr: &str, ready: bool) -> String {
    let details = stderr.trim();
    let state = if ready {
        "El puente se inició, pero no devolvió una respuesta final"
    } else {
        "El puente no confirmó que estuviera listo"
    };
    if details.is_empty() {
        format!("{state} (estado del proceso: {status}).")
    } else {
        format!("{state} (estado del proceso: {status}): {details}")
    }
}

#[cfg(test)]
fn request_from_bridge(app: Option<&AppHandle>, request: Value) -> Result<BridgeReply, String> {
    let BridgeLaunch {
        mut child,
        root,
        python,
    } = spawn_bridge()?;
    let request_line = serde_json::to_string(&request).map_err(|error| error.to_string())?;
    let request_identifier = request.get("id").cloned();
    let mut stdin = child
        .stdin
        .take()
        .ok_or_else(|| "El puente no abrió stdin".to_string())?;
    stdin
        .write_all(format!("{request_line}\n").as_bytes())
        .map_err(|error| format!("No se pudo enviar la solicitud al puente: {error}"))?;

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "El puente no abrió stdout".to_string())?;
    let stderr_reader = collect_stderr(child.stderr.take());
    let (sender, receiver) = mpsc::channel::<Result<String, String>>();
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            let line = line.map_err(|error| error.to_string());
            if sender.send(line).is_err() {
                break;
            }
        }
    });

    let started = Instant::now();
    let mut ready = false;
    let mut response = None;
    let mut read_error = None;
    while started.elapsed() < BRIDGE_TIMEOUT {
        let remaining = BRIDGE_TIMEOUT.saturating_sub(started.elapsed());
        match receiver.recv_timeout(remaining) {
            Ok(Ok(line)) => match serde_json::from_str::<Value>(&line) {
                Ok(value) => {
                    let event_type = value.get("type").and_then(Value::as_str);
                    if event_type == Some("ready") {
                        ready = true;
                        continue;
                    }
                    if let Some(app) = app {
                        emit_event(app, value.clone());
                    }
                    let is_final =
                        matches!(event_type, Some("result" | "error" | "cancel_requested"));
                    if is_final && value.get("id") == request_identifier.as_ref() {
                        response = Some(value);
                        break;
                    }
                }
                Err(error) => {
                    read_error = Some(format!("El puente devolvió JSON inválido: {error}"));
                    break;
                }
            },
            Ok(Err(error)) => {
                read_error = Some(format!("No se pudo leer la respuesta del puente: {error}"));
                break;
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {
                read_error = Some(format!(
                    "El puente no respondió en {} segundos.",
                    BRIDGE_TIMEOUT.as_secs()
                ));
                break;
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        }
    }

    let _ = stdin.write_all(b"{\"id\":\"tauri-shutdown\",\"command\":\"shutdown\"}\n");
    drop(stdin);
    let status = child.wait().map_err(|error| error.to_string())?;
    let stderr = stderr_reader.join().unwrap_or_default();

    if let Some(value) = response {
        return Ok(BridgeReply { value, ready });
    }

    let reason = read_error.unwrap_or_else(|| bridge_error(status, &stderr, ready));
    let stderr = stderr.trim();
    if stderr.is_empty() {
        Err(format!(
            "{reason} [raíz: {}; Python: {}]",
            root.display(),
            python.display()
        ))
    } else {
        Err(format!(
            "{reason} [raíz: {}; Python: {}; stderr: {stderr}]",
            root.display(),
            python.display()
        ))
    }
}

// Fuera del hilo principal: una vista previa o un análisis largo no detienen la ventana ni otras solicitudes.
#[tauri::command(async)]
fn bridge_request(
    app: AppHandle,
    state: State<'_, PersistentBridge>,
    request: Value,
) -> Result<Value, String> {
    persistent_request(&app, &state, request).map(|reply| reply.0)
}

#[tauri::command]
fn engine_diagnostics(app: AppHandle, state: State<'_, PersistentBridge>) -> Value {
    let root = workspace_root();
    let python = python_executable(&root);
    let request = json!({
        "id": "engine-diagnostics",
        "command": "list_tools",
    });
    match persistent_request(&app, &state, request) {
        Ok((value, bridge_root, bridge_executable)) => {
            let tools = value
                .get("tools")
                .and_then(Value::as_array)
                .cloned()
                .unwrap_or_default();
            let audio_available = tools.iter().any(|tool| {
                tool.get("operation_id").and_then(Value::as_str) == Some("audio_to_text")
            });
            let catalog_count = tools.len();
            let ok = catalog_count >= EXPECTED_TOOL_COUNT && audio_available;
            json!({
                "ok": ok,
                "workspaceRoot": bridge_root.display().to_string(),
                "pythonExecutable": bridge_executable.display().to_string(),
                "bridgeReady": true,
                "catalogCount": catalog_count,
                "audioAvailable": audio_available,
                "message": if ok {
                    "El motor respondió correctamente.".to_string()
                } else {
                    format!("El catálogo está incompleto ({catalog_count} herramientas).")
                },
            })
        }
        Err(error) => json!({
            "ok": false,
            "workspaceRoot": root.display().to_string(),
            "pythonExecutable": python.display().to_string(),
            "bridgeReady": false,
            "catalogCount": 0,
            "audioAvailable": false,
            "message": error,
        }),
    }
}

#[tauri::command]
fn start_operation(
    app: AppHandle,
    state: State<'_, PersistentBridge>,
    request: Value,
) -> Result<Value, String> {
    let request_id = request
        .get("id")
        .and_then(Value::as_str)
        .unwrap_or("operation")
        .to_string();
    let mut holder = state
        .0
        .lock()
        .map_err(|_| "No se pudo bloquear el puente persistente".to_string())?;
    let runtime = ensure_persistent_bridge(&app, &mut holder)?;
    write_persistent_request(runtime, &request)?;

    Ok(json!({"ok": true, "id": request_id}))
}

#[tauri::command]
fn cancel_operation(
    app: AppHandle,
    state: State<'_, PersistentBridge>,
    request_id: String,
) -> Result<Value, String> {
    let cancel_request = json!({
        "id": format!("cancel-{request_id}"),
        "command": "cancel_operation",
        "request_id": request_id,
    });
    let mut holder = state
        .0
        .lock()
        .map_err(|_| "No se pudo bloquear el puente persistente".to_string())?;
    let runtime = ensure_persistent_bridge(&app, &mut holder)?;
    write_persistent_request(runtime, &cancel_request)?;
    Ok(json!({"ok": true}))
}

#[tauri::command]
fn open_path(path: String) -> Result<(), String> {
    let path = Path::new(&path);
    if !path.exists() {
        return Err(format!("No existe la ruta: {}", path.display()));
    }

    #[cfg(target_os = "windows")]
    Command::new("explorer")
        .arg(path)
        .spawn()
        .map_err(|error| format!("No se pudo abrir la ruta: {error}"))?;

    #[cfg(target_os = "macos")]
    Command::new("open")
        .arg(path)
        .spawn()
        .map_err(|error| format!("No se pudo abrir la ruta: {error}"))?;

    #[cfg(all(unix, not(target_os = "macos")))]
    Command::new("xdg-open")
        .arg(path)
        .spawn()
        .map_err(|error| format!("No se pudo abrir la ruta: {error}"))?;

    Ok(())
}

#[tauri::command]
fn open_file(path: String) -> Result<(), String> {
    let path = Path::new(&path);
    if !path.is_file() {
        return Err(format!("No existe el archivo: {}", path.display()));
    }

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::ffi::OsStrExt;
        use windows_sys::Win32::UI::Shell::ShellExecuteW;
        use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

        let verb: Vec<u16> = "open".encode_utf16().chain(std::iter::once(0)).collect();
        let wide_path: Vec<u16> = path.as_os_str().encode_wide().chain(std::iter::once(0)).collect();
        let result = unsafe {
            ShellExecuteW(
                std::ptr::null_mut(),
                verb.as_ptr(),
                wide_path.as_ptr(),
                std::ptr::null(),
                std::ptr::null(),
                SW_SHOWNORMAL,
            )
        };
        if result as isize <= 32 {
            return Err(format!("No se pudo abrir el archivo: {}", path.display()));
        }
    }

    #[cfg(target_os = "macos")]
    Command::new("open")
        .arg(path)
        .spawn()
        .map_err(|error| format!("No se pudo abrir el archivo: {error}"))?;

    #[cfg(all(unix, not(target_os = "macos")))]
    Command::new("xdg-open")
        .arg(path)
        .spawn()
        .map_err(|error| format!("No se pudo abrir el archivo: {error}"))?;

    Ok(())
}

fn canonical_pdf(path: &str) -> Result<PathBuf, String> {
    let candidate = PathBuf::from(path);
    if candidate
        .extension()
        .and_then(|value| value.to_str())
        .map(str::to_ascii_lowercase)
        .as_deref()
        != Some("pdf")
    {
        return Err("Solo se pueden autorizar archivos PDF.".to_string());
    }
    let canonical = candidate
        .canonicalize()
        .map_err(|error| format!("No se pudo abrir el PDF: {error}"))?;
    if !canonical.is_file() {
        return Err("La ruta seleccionada no es un archivo.".to_string());
    }
    Ok(canonical)
}

#[tauri::command]
fn authorize_pdf_path(
    state: State<'_, AuthorizedPdfPaths>,
    path: String,
) -> Result<String, String> {
    let canonical = canonical_pdf(&path)?;
    state
        .0
        .lock()
        .map_err(|_| "No se pudo bloquear la lista de archivos autorizados".to_string())?
        .insert(canonical.clone());
    Ok(canonical.display().to_string())
}

#[tauri::command]
fn read_pdf_bytes(
    state: State<'_, AuthorizedPdfPaths>,
    path: String,
) -> Result<IpcResponse, String> {
    let canonical = canonical_pdf(&path)?;
    let authorized = state
        .0
        .lock()
        .map_err(|_| "No se pudo bloquear la lista de archivos autorizados".to_string())?
        .contains(&canonical);
    if !authorized {
        return Err(
            "El PDF no fue autorizado mediante el selector de archivos o arrastre.".to_string(),
        );
    }
    let metadata = canonical
        .metadata()
        .map_err(|error| format!("No se pudo inspeccionar el PDF: {error}"))?;
    if metadata.len() > 1024 * 1024 * 1024 {
        return Err("El PDF supera el limite de 1 GB del editor.".to_string());
    }
    let bytes = fs::read(&canonical).map_err(|error| format!("No se pudo leer el PDF: {error}"))?;
    Ok(IpcResponse::new(bytes))
}

#[tauri::command]
fn open_external(url: String) -> Result<(), String> {
    const ALLOWED_URLS: [&str; 2] = [
        "https://github.com/SoleipDreams/everend-utensils",
        "https://ko-fi.com/heinzdbv",
    ];

    if !ALLOWED_URLS.contains(&url.as_str()) {
        return Err("El enlace externo no está permitido.".to_string());
    }

    #[cfg(target_os = "windows")]
    Command::new("explorer")
        .arg(&url)
        .spawn()
        .map_err(|error| format!("No se pudo abrir el enlace: {error}"))?;

    #[cfg(target_os = "macos")]
    Command::new("open")
        .arg(&url)
        .spawn()
        .map_err(|error| format!("No se pudo abrir el enlace: {error}"))?;

    #[cfg(all(unix, not(target_os = "macos")))]
    Command::new("xdg-open")
        .arg(&url)
        .spawn()
        .map_err(|error| format!("No se pudo abrir el enlace: {error}"))?;

    Ok(())
}

#[cfg(windows)]
fn startup_registry_status() -> Result<bool, String> {
    const RUN_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";
    let output = Command::new("reg.exe")
        .args(["query", RUN_KEY, "/v", "EverendUtensils"])
        .output()
        .map_err(|error| format!("No se pudo consultar el inicio de Windows: {error}"))?;
    Ok(output.status.success())
}

#[tauri::command]
fn get_startup_status() -> StartupStatus {
    if cfg!(debug_assertions) {
        return StartupStatus {
            supported: false,
            enabled: false,
            explanation: Some("El inicio con Windows se configura en la aplicación instalada.".to_string()),
        };
    }

    #[cfg(windows)]
    {
        match startup_registry_status() {
            Ok(enabled) => StartupStatus { supported: true, enabled, explanation: None },
            Err(error) => StartupStatus { supported: false, enabled: false, explanation: Some(error) },
        }
    }
    #[cfg(not(windows))]
    {
        StartupStatus {
            supported: false,
            enabled: false,
            explanation: Some("El inicio automático está disponible para Windows.".to_string()),
        }
    }
}

#[tauri::command]
fn set_startup_enabled(enabled: bool) -> Result<StartupStatus, String> {
    if cfg!(debug_assertions) {
        return Err("El inicio con Windows se configura en la aplicación instalada.".to_string());
    }
    #[cfg(windows)]
    {
        const RUN_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";
        if enabled {
            let executable = std::env::current_exe()
                .map_err(|error| format!("No se pudo localizar Everend Utensils: {error}"))?;
            let value = format!("\"{}\" --minimized", executable.display());
            let output = Command::new("reg.exe")
                .args(["add", RUN_KEY, "/v", "EverendUtensils", "/t", "REG_SZ", "/d", &value, "/f"])
                .output()
                .map_err(|error| format!("No se pudo activar el inicio con Windows: {error}"))?;
            if !output.status.success() {
                return Err(String::from_utf8_lossy(&output.stderr).trim().to_string());
            }
        } else if startup_registry_status()? {
            let output = Command::new("reg.exe")
                .args(["delete", RUN_KEY, "/v", "EverendUtensils", "/f"])
                .output()
                .map_err(|error| format!("No se pudo desactivar el inicio con Windows: {error}"))?;
            if !output.status.success() {
                return Err(String::from_utf8_lossy(&output.stderr).trim().to_string());
            }
        }
        let enabled = startup_registry_status()?;
        Ok(StartupStatus { supported: true, enabled, explanation: None })
    }
    #[cfg(not(windows))]
    {
        let _ = enabled;
        Err("El inicio automático está disponible para Windows.".to_string())
    }
}

fn install_system_tray(app: &tauri::App) -> tauri::Result<()> {
    let open_item = MenuItem::with_id(app, "open", "Abrir Everend Utensils", true, None::<&str>)?;
    let separator = PredefinedMenuItem::separator(app)?;
    let exit_item = MenuItem::with_id(app, "exit", "Salir", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open_item, &separator, &exit_item])?;
    let mut tray = TrayIconBuilder::with_id("everend-utensils-tray")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .tooltip("Everend Utensils")
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "exit" => app.exit(0),
            _ => {}
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)?;
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .manage(PersistentBridge::default())
        .manage(AuthorizedPdfPaths::default())
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            install_system_tray(app)?;
            if std::env::args().any(|argument| argument == "--minimized") {
                if let Some(window) = app.get_webview_window("main") {
                    window.hide()?;
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            bridge_request,
            engine_diagnostics,
            start_operation,
            cancel_operation,
            authorize_pdf_path,
            read_pdf_bytes,
            pasted_images::store_pasted_image,
            pasted_images::clean_pasted_images,
            open_path,
            open_file,
            open_external,
            get_startup_status,
            set_startup_enabled
        ])
        .run(tauri::generate_context!())
        .expect("error while running Everend Utensils");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rust_bridge_receives_the_complete_python_catalog() {
        let reply = request_from_bridge(
            None,
            json!({"id": "rust-bridge-test", "command": "list_tools"}),
        )
        .expect("Rust debe poder consultar el puente Python");
        let tools = reply
            .value
            .get("tools")
            .and_then(Value::as_array)
            .expect("El puente debe devolver tools");
        assert!(
            reply.ready,
            "El puente debe emitir ready antes del catálogo"
        );
        assert!(
            tools.len() >= EXPECTED_TOOL_COUNT,
            "El catálogo debe incluir todas las operaciones"
        );
        assert!(tools.iter().any(|tool| {
            tool.get("operation_id").and_then(Value::as_str) == Some("audio_to_text")
        }));
    }

    #[test]
    fn external_links_are_restricted_to_the_project_destinations() {
        let result = open_external("https://example.com".to_string());
        assert!(result.is_err());
    }
}
