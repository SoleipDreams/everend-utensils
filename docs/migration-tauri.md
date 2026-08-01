# Migración incremental hacia Tauri + Rust

## Decisión

Everend conservará temporalmente el motor Python y añadirá una interfaz Tauri con frontend TypeScript. Rust será la capa nativa y de orquestación; Python seguirá ejecutando las operaciones que ya dependen de Pillow, PyMuPDF, pdf2docx, Whisper y FFmpeg.

## Arquitectura objetivo

```text
Frontend Tauri (TypeScript)
        │ JSONL / eventos de progreso
        ▼
Bridge Python como sidecar
        │ OperationRequest / OperationResult
        ▼
OperationService → PDFProcessor / ImageProcessor / AudioProcessor
```

En una fase posterior, las operaciones que convenga optimizar podrán migrarse a crates Rust sin cambiar el contrato del frontend.

## Contrato inicial

El ejecutable `everend-bridge` recibirá una solicitud JSON por línea y devolverá eventos JSON por línea.

Solicitudes disponibles:

- `list_tools`: devuelve el catálogo de operaciones y sus restricciones.
- `validate_files`: valida extensión, cantidad y existencia.
- `inspect_pdf`: describe páginas, texto, formularios, metadatos y firmas para el editor interactivo.
- `export_pdf_session`: aplica un manifiesto no destructivo, exporta de forma atómica y firma opcionalmente con PAdES.
- `run_operation`: ejecuta una operación y emite `accepted`, `progress`, `result` o `error`.
- `cancel_operation`: solicita cancelación cooperativa mediante el id de la operación.
- `shutdown`: detiene el puente.

stdout queda reservado para JSON. Los mensajes de las librerías se redirigen a stderr para no romper el protocolo.

## Etapas

1. Contrato JSONL y pruebas de catálogo/validación — completado.
2. Scaffold Tauri + frontend TypeScript + primera pantalla — completado.
3. Dashboard y flujo dirigido/automático sobre el contrato real — completado.
4. Empaquetado del puente Python como sidecar persistente — completado para Windows x64.
5. Migración selectiva de operaciones a Rust.
