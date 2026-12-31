//! Pictures pasted from the clipboard, stored where the engine can read them.
//!
//! The interface sends only the picture. It never chooses the folder or the name, so this gives it no access
//! to any other file.

use std::collections::HashSet;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::Value;
use tauri::{ipc::InvokeBody, AppHandle, Manager};

const FOLDER: &str = "pasted-images";
const PREFIX: &str = "pasted-";
const MAX_BYTES: usize = 40 * 1024 * 1024;
/// A picture may belong to an editor that is open and has not saved its draft yet.
const MIN_AGE: Duration = Duration::from_secs(24 * 60 * 60);

static COUNTER: AtomicU32 = AtomicU32::new(0);

/// Extension according to the content. What the clipboard says about the type is not trusted.
fn image_extension(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        Some("png")
    } else if bytes.starts_with(b"\xff\xd8\xff") {
        Some("jpg")
    } else if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WEBP") {
        Some("webp")
    } else if bytes.starts_with(b"II*\0") || bytes.starts_with(b"MM\0*") {
        Some("tif")
    } else if bytes.starts_with(b"BM") && bytes.len() > 26 {
        Some("bmp")
    } else {
        None
    }
}

fn store(folder: &Path, bytes: &[u8]) -> Result<PathBuf, String> {
    if bytes.len() > MAX_BYTES {
        return Err("La imagen pegada supera el límite de 40 MB.".to_string());
    }
    let extension = image_extension(bytes)
        .ok_or_else(|| "El portapapeles no contiene una imagen compatible.".to_string())?;
    fs::create_dir_all(folder)
        .map_err(|error| format!("No se pudo guardar la imagen pegada: {error}"))?;
    let moment = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis();
    let number = COUNTER.fetch_add(1, Ordering::Relaxed);
    let path = folder.join(format!(
        "{PREFIX}{moment}-{}-{number}.{extension}",
        std::process::id()
    ));
    let written = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&path)
        .and_then(|mut file| file.write_all(bytes));
    if let Err(error) = written {
        let _ = fs::remove_file(&path);
        return Err(format!("No se pudo guardar la imagen pegada: {error}"));
    }
    Ok(path)
}

/// Delete the old pictures that no draft uses. Anything else in the folder is left alone.
fn clean(folder: &Path, keep: &[String], min_age: Duration) -> usize {
    let used: HashSet<String> = keep
        .iter()
        .filter_map(|path| Path::new(path).file_name())
        .map(|name| name.to_string_lossy().to_lowercase())
        .collect();
    let Ok(entries) = fs::read_dir(folder) else {
        return 0;
    };
    entries
        .flatten()
        .filter(|entry| {
            let name = entry.file_name().to_string_lossy().to_lowercase();
            let old = entry
                .metadata()
                .ok()
                .filter(|details| details.is_file())
                .and_then(|details| details.modified().ok())
                .and_then(|modified| modified.elapsed().ok())
                .is_some_and(|age| age >= min_age);
            name.starts_with(PREFIX) && old && !used.contains(&name)
        })
        .filter(|entry| fs::remove_file(entry.path()).is_ok())
        .count()
}

fn folder(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_local_data_dir()
        .map(|directory| directory.join(FOLDER))
        .map_err(|error| format!("No se encontró la carpeta de datos de la aplicación: {error}"))
}

fn body_bytes(body: &InvokeBody) -> Result<Vec<u8>, String> {
    match body {
        InvokeBody::Raw(bytes) => Ok(bytes.clone()),
        // Without the fast channel, the bytes arrive as a list of numbers.
        InvokeBody::Json(Value::Array(values)) if values.len() <= MAX_BYTES => values
            .iter()
            .map(|value| value.as_u64().and_then(|number| u8::try_from(number).ok()))
            .collect::<Option<Vec<u8>>>()
            .ok_or_else(|| "La imagen pegada no es válida.".to_string()),
        _ => Err("La imagen pegada no es válida.".to_string()),
    }
}

#[tauri::command]
pub fn store_pasted_image(
    app: AppHandle,
    request: tauri::ipc::Request<'_>,
) -> Result<String, String> {
    let path = store(&folder(&app)?, &body_bytes(request.body())?)?;
    Ok(path.display().to_string())
}

#[tauri::command]
pub fn clean_pasted_images(app: AppHandle, keep: Vec<String>) -> Result<usize, String> {
    Ok(clean(&folder(&app)?, &keep, MIN_AGE))
}

#[cfg(test)]
mod tests {
    use super::*;

    const PNG: &[u8] = b"\x89PNG\r\n\x1a\nrest";

    fn temporary(name: &str) -> PathBuf {
        let path =
            std::env::temp_dir().join(format!("everend-pasted-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        path
    }

    #[test]
    fn only_pictures_of_a_reasonable_size_are_stored() {
        let folder = temporary("store");
        let first = store(&folder, PNG).unwrap();
        let second = store(&folder, PNG).unwrap();
        assert_ne!(first, second);
        assert_eq!(first.parent(), Some(folder.as_path()));
        assert_eq!(first.extension().unwrap(), "png");
        assert_eq!(fs::read(&first).unwrap(), PNG);
        assert!(store(&folder, b"MZ this is a program").is_err());
        assert!(store(&folder, b"").is_err());
        let mut large = PNG.to_vec();
        large.resize(MAX_BYTES + 1, 0);
        assert!(store(&folder, &large).is_err());
        assert_eq!(fs::read_dir(&folder).unwrap().count(), 2);
        fs::remove_dir_all(&folder).unwrap();
    }

    #[test]
    fn cleaning_keeps_what_is_used_recent_or_foreign() {
        let folder = temporary("clean");
        let used = store(&folder, PNG).unwrap();
        let unused = store(&folder, PNG).unwrap();
        let foreign = folder.join("notes.png");
        fs::write(&foreign, PNG).unwrap();
        let keep = vec![used.display().to_string()];
        assert_eq!(clean(&folder, &keep, MIN_AGE), 0);
        assert_eq!(clean(&folder, &keep, Duration::ZERO), 1);
        assert!(used.exists() && foreign.exists() && !unused.exists());
        fs::remove_dir_all(&folder).unwrap();
    }

    #[test]
    fn the_bytes_arrive_through_either_channel() {
        assert_eq!(
            body_bytes(&InvokeBody::Raw(vec![1, 2])).unwrap(),
            vec![1, 2]
        );
        assert_eq!(
            body_bytes(&InvokeBody::Json(serde_json::json!([1, 255]))).unwrap(),
            vec![1, 255]
        );
        assert!(body_bytes(&InvokeBody::Json(serde_json::json!([256]))).is_err());
        assert!(body_bytes(&InvokeBody::Json(serde_json::json!({"path": "C:/x"}))).is_err());
    }
}
