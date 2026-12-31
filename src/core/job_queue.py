"""Cola secuencial e historial local compartidos por la app y el servidor MCP."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from .models import OperationRequest
from .operation_service import OperationService
from ..processors.pdf_edit_script import PDFEditScript
from ..utils.config import Config
from ..utils.file_manager import OutputManager


JOB_STATES = ("queued", "running", "completed", "failed", "cancelled", "interrupted")
# Estos parámetros nunca se escriben en disco: solo viven en el proceso que los recibió.
# Los de la firma identifican a quien firma y las palabras privadas son datos personales, así que tampoco deben quedar en el historial.
SECRET_PARAMETERS = frozenset({
    "password", "private_words", "certificate_password", "certificate_path", "certificate_id", "signature_reason", "signature_location", "tsa_url",
})
JobEventCallback = Callable[[dict[str, Any]], None]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobStore:
    """Persistencia SQLite de trabajos y carpetas aprobadas."""

    def __init__(self, database_path: Optional[Path] = None) -> None:
        self.path = Path(database_path or (Config.get_cache_folder() / "jobs.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    operation_id TEXT NOT NULL,
                    input_files TEXT NOT NULL,
                    parameters TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    updated_at TEXT NOT NULL,
                    finished_at TEXT,
                    output_files TEXT NOT NULL DEFAULT '[]',
                    metadata TEXT NOT NULL DEFAULT '{}',
                    error TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    owner_pid INTEGER,
                    approval_required INTEGER NOT NULL DEFAULT 0,
                    output_folder TEXT NOT NULL DEFAULT '',
                    create_subfolders INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status, created_at);
                CREATE TABLE IF NOT EXISTS approved_folders (
                    id TEXT PRIMARY KEY,
                    path TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );
                """
            )
            try:
                connection.execute("ALTER TABLE jobs ADD COLUMN approval_required INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise
            for column, definition in (
                ("output_folder", "TEXT NOT NULL DEFAULT ''"),
                ("create_subfolders", "INTEGER NOT NULL DEFAULT 1"),
            ):
                try:
                    connection.execute(f"ALTER TABLE jobs ADD COLUMN {column} {definition}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc).lower():
                        raise

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict[str, Any]:
        job = dict(row)
        job["input_files"] = json.loads(job["input_files"])
        job["parameters"] = json.loads(job["parameters"])
        job["output_files"] = json.loads(job["output_files"])
        job["metadata"] = json.loads(job["metadata"])
        job["approval_required"] = bool(job.get("approval_required", 0))
        job["create_subfolders"] = bool(job.get("create_subfolders", 1))
        job.pop("cancel_requested", None)
        job.pop("owner_pid", None)
        return job

    def enqueue(
        self,
        operation_id: str,
        input_files: list[str],
        parameters: dict[str, Any],
        job_id: Optional[str] = None,
        approval_required: bool = False,
        output_folder: Optional[str | Path] = None,
        create_subfolders: Optional[bool] = None,
        owner_pid: Optional[int] = None,
    ) -> dict[str, Any]:
        """Añade un trabajo. Con owner_pid, solo ese proceso puede ejecutarlo."""
        parameters = {key: value for key, value in parameters.items() if key not in SECRET_PARAMETERS}
        identifier = job_id or str(uuid.uuid4())
        now = _now()
        config = Config()
        saved_output_folder = str(Path(output_folder or config.get_output_folder()).expanduser())
        saved_subfolders = config.get_create_output_subfolders() if create_subfolders is None else bool(create_subfolders)
        with closing(self._connect()) as connection:
            connection.execute(
                "INSERT INTO jobs (id, operation_id, input_files, parameters, status, created_at, updated_at, "
                "approval_required, output_folder, create_subfolders, owner_pid) "
                "VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)",
                (
                    identifier,
                    operation_id,
                    json.dumps(input_files, ensure_ascii=False),
                    json.dumps(parameters, ensure_ascii=False),
                    now,
                    now,
                    int(approval_required),
                    saved_output_folder,
                    int(saved_subfolders),
                    owner_pid,
                ),
            )
        return self.get_job(identifier) or {}

    def claim_next(self, owner_pid: int) -> Optional[dict[str, Any]]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM jobs WHERE status = 'running' LIMIT 1").fetchone():
                connection.execute("COMMIT")
                return None
            row = connection.execute(
                "SELECT * FROM jobs WHERE status = 'queued' AND (owner_pid IS NULL OR owner_pid = ?) ORDER BY created_at, rowid LIMIT 1",
                (owner_pid,),
            ).fetchone()
            if row is None:
                connection.execute("COMMIT")
                return None
            now = _now()
            connection.execute(
                "UPDATE jobs SET status = 'running', started_at = ?, updated_at = ?, owner_pid = ? "
                "WHERE id = ? AND status = 'queued'",
                (now, now, owner_pid, row["id"]),
            )
            claimed = connection.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
            connection.execute("COMMIT")
        return self._decode(claimed) if claimed else None

    def update_progress(self, job_id: str, progress: int) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                "UPDATE jobs SET progress = ?, updated_at = ? WHERE id = ? AND status = 'running'",
                (max(0, min(100, int(progress))), _now(), job_id),
            )

    def finish(
        self,
        job_id: str,
        status: str,
        output_files: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> None:
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError(f"Estado final no válido: {status}")
        with closing(self._connect()) as connection:
            connection.execute(
                "UPDATE jobs SET status = CASE WHEN status = 'interrupted' THEN status "
                "WHEN cancel_requested = 1 THEN 'cancelled' ELSE ? END, progress = CASE "
                "WHEN ? = 'completed' AND cancel_requested = 0 THEN 100 ELSE progress END, "
                "output_files = ?, metadata = ?, error = CASE WHEN cancel_requested = 1 "
                "THEN 'Trabajo cancelado.' ELSE ? END, finished_at = ?, updated_at = ? "
                "WHERE id = ? AND status = 'running'",
                (
                    status,
                    status,
                    json.dumps(output_files or [], ensure_ascii=False),
                    json.dumps(metadata or {}, ensure_ascii=False, default=str),
                    error,
                    _now(),
                    _now(),
                    job_id,
                ),
            )

    def is_cancelled(self, job_id: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT status, cancel_requested FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return row is None or bool(row["cancel_requested"]) or row["status"] in {
            "cancelled",
            "interrupted",
        }

    def cancel(self, job_id: str) -> Optional[dict[str, Any]]:
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                connection.execute("COMMIT")
                return None
            if row["status"] == "queued":
                now = _now()
                connection.execute(
                    "UPDATE jobs SET status = 'cancelled', cancel_requested = 1, "
                    "error = 'Trabajo cancelado antes de iniciar.', finished_at = ?, updated_at = ? "
                    "WHERE id = ?",
                    (now, now, job_id),
                )
            elif row["status"] == "running":
                connection.execute(
                    "UPDATE jobs SET cancel_requested = 1, updated_at = ? WHERE id = ?",
                    (_now(), job_id),
                )
            connection.execute("COMMIT")
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._decode(row) if row else None

    def list_jobs(self, limit: int = 100, status: Optional[str] = None) -> list[dict[str, Any]]:
        limit = max(1, min(500, int(limit)))
        query = "SELECT * FROM jobs"
        values: tuple[Any, ...] = ()
        if status:
            query += " WHERE status = ?"
            values = (status,)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        values += (limit,)
        with closing(self._connect()) as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._decode(row) for row in rows]

    def interrupt_unfinished(self, owner_pid: Optional[int] = None) -> None:
        clauses = "status IN ('queued', 'running')"
        values: tuple[Any, ...] = (_now(), _now())
        if owner_pid is not None:
            clauses += " AND owner_pid = ?"
            values += (owner_pid,)
        with closing(self._connect()) as connection:
            connection.execute(
                f"UPDATE jobs SET status = 'interrupted', cancel_requested = 1, "
                f"error = 'Trabajo interrumpido al cerrar el motor.', finished_at = ?, updated_at = ? "
                f"WHERE {clauses}",
                values,
            )

    def add_approved_folder(self, folder: str | Path) -> dict[str, str]:
        path = Path(folder).expanduser().resolve(strict=True)
        if not path.is_dir():
            raise ValueError("La ruta aprobada debe ser una carpeta existente.")
        identifier = uuid.uuid5(uuid.NAMESPACE_URL, str(path).casefold()).hex[:16]
        with closing(self._connect()) as connection:
            connection.execute(
                "INSERT INTO approved_folders (id, path, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(path) DO NOTHING",
                (identifier, str(path), _now()),
            )
            row = connection.execute(
                "SELECT id, path FROM approved_folders WHERE path = ?", (str(path),)
            ).fetchone()
        return {"id": row["id"], "path": row["path"]}

    def remove_approved_folder(self, folder_id: str) -> bool:
        with closing(self._connect()) as connection:
            cursor = connection.execute("DELETE FROM approved_folders WHERE id = ?", (folder_id,))
        return cursor.rowcount > 0

    def list_approved_folders(self) -> list[dict[str, str]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT id, path, created_at FROM approved_folders ORDER BY path COLLATE NOCASE"
            ).fetchall()
        return [dict(row) for row in rows]

    def approved_file(self, candidate: str | Path) -> Path:
        target = Path(candidate).expanduser().resolve(strict=True)
        if not target.is_file():
            raise ValueError("La ruta aprobada debe señalar a un archivo existente.")
        for folder in self.list_approved_folders():
            root = Path(folder["path"]).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                continue
            return target
        raise PermissionError("El archivo no está dentro de una carpeta aprobada en Everend Utensils.")

    def approved_directory(self, candidate: str | Path) -> Path:
        target = Path(candidate).expanduser().resolve(strict=True)
        if not target.is_dir():
            raise ValueError("La ruta indicada no es una carpeta.")
        for folder in self.list_approved_folders():
            root = Path(folder["path"])
            if root.exists() and target.is_relative_to(root.resolve()):
                return target
        raise PermissionError("La carpeta no está dentro de una carpeta aprobada en Everend Utensils.")

    def browse_approved_files(
        self,
        folder_id: str,
        relative_path: str = "",
        recursive: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        folders = {folder["id"]: Path(folder["path"]).resolve() for folder in self.list_approved_folders()}
        root = folders.get(folder_id)
        if root is None:
            raise KeyError("La carpeta aprobada ya no está disponible.")
        requested = (root / relative_path).resolve(strict=True)
        try:
            requested.relative_to(root)
        except ValueError as exc:
            raise PermissionError("La ruta sale de la carpeta aprobada.") from exc
        if not requested.is_dir():
            raise ValueError("La ruta indicada no es una carpeta.")
        limit = max(1, min(500, int(limit)))
        iterator = requested.rglob("*") if recursive else requested.iterdir()
        entries: list[dict[str, Any]] = []
        for item in iterator:
            try:
                canonical = item.resolve(strict=True)
                canonical.relative_to(root)
            except (OSError, ValueError):
                continue
            if not canonical.is_file():
                continue
            stat = canonical.stat()
            entries.append(
                {
                    "path": str(canonical),
                    "name": canonical.name,
                    "relative_path": str(canonical.relative_to(root)),
                    "size_bytes": stat.st_size,
                    "extension": canonical.suffix.lower(),
                }
            )
            if len(entries) >= limit:
                break
        return sorted(entries, key=lambda item: item["relative_path"].casefold())


class _JobCancellationToken:
    def __init__(self, store: JobStore, job_id: str) -> None:
        self._store = store
        self._job_id = job_id

    @property
    def is_cancelled(self) -> bool:
        return self._store.is_cancelled(self._job_id)

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise RuntimeError("La operación fue cancelada o interrumpida.")


class JobManager:
    """Consume de forma FIFO una cola SQLite, también compartida entre procesos."""

    def __init__(self, store: Optional[JobStore] = None, event_callback: Optional[JobEventCallback] = None) -> None:
        self.store = store or JobStore()
        self._event_callback = event_callback
        self._secrets: dict[str, dict[str, Any]] = {}
        self._from_person: set[str] = set()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._worker = threading.Thread(target=self._run, name="everend-job-queue", daemon=True)
        self._worker.start()

    def enqueue(
        self,
        operation_id: str,
        input_files: list[str],
        parameters: dict[str, Any],
        job_id: Optional[str] = None,
        approval_required: bool = False,
        output_folder: Optional[str | Path] = None,
        create_subfolders: Optional[bool] = None,
        from_person: bool = False,
    ) -> dict[str, Any]:
        """``from_person`` solo lo indica la aplicación. No se guarda, así que otro proceso no puede heredarlo."""
        from .operation_registry import OperationRegistry

        definition = OperationRegistry.get(operation_id)
        OperationRegistry.require_person(operation_id, from_person)
        if definition.execution_mode != "batch":
            raise ValueError("El editor PDF interactivo no se puede ejecutar desde una cola de trabajos.")
        identifier = job_id or str(uuid.uuid4())
        secrets = {key: value for key, value in parameters.items() if key in SECRET_PARAMETERS}
        if secrets:
            self._secrets[identifier] = secrets
        if definition.person_only:
            self._from_person.add(identifier)
        try:
            return self.store.enqueue(
                operation_id,
                input_files,
                parameters,
                identifier,
                approval_required,
                output_folder,
                create_subfolders,
                os.getpid() if secrets or definition.person_only else None,
            )
        except Exception:
            self._secrets.pop(identifier, None)
            self._from_person.discard(identifier)
            raise

    def _emit(self, payload: dict[str, Any]) -> None:
        if self._event_callback:
            try:
                self._event_callback(payload)
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            job = self.store.claim_next(os.getpid())
            if job is None:
                self._wake.wait(0.35)
                self._wake.clear()
                continue
            self._process(job)

    def _process(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        parameters = {**job["parameters"], **self._secrets.pop(job_id, {})}
        from_person = job_id in self._from_person
        self._from_person.discard(job_id)
        token = _JobCancellationToken(self.store, job_id)
        try:
            output_folder = Path(job.get("output_folder") or Config().get_output_folder())
            manager = OutputManager(
                output_folder,
                create_subfolders=job["create_subfolders"],
            )
            service = OperationService(manager)
            input_files = job["input_files"]
            if job.get("approval_required"):
                input_files = [str(self.store.approved_file(path)) for path in input_files]
                for path in PDFEditScript.image_paths(job["parameters"].get("edits")):
                    self.store.approved_file(path)
                if parameters.get("table"):
                    parameters["table"] = str(self.store.approved_file(parameters["table"]))
            request = OperationRequest(
                job["operation_id"],
                [Path(path) for path in input_files],
                parameters,
                output_folder,
                from_person,
            )

            def progress(value: int) -> None:
                self.store.update_progress(job_id, value)
                self._emit({"id": job_id, "type": "progress", "ok": True, "value": value})

            def status(message: str) -> None:
                self._emit({"id": job_id, "type": "console", "ok": True, "message": message})

            def item(event: dict[str, Any]) -> None:
                self._emit({"id": job_id, "type": "item", "ok": True, **event})

            import contextlib
            import sys

            with contextlib.redirect_stdout(sys.stderr):
                result = service.run(
                    request,
                    progress_callback=progress,
                    cancellation_token=token,
                    status_callback=status,
                    item_callback=item,
                )
            self.store.finish(
                job_id,
                "completed",
                [str(path) for path in result.output_files],
                result.metadata,
            )
            current = self.store.get_job(job_id) or {}
            if current.get("status") == "completed":
                self._emit(
                    {
                        "id": job_id,
                        "type": "result",
                        "ok": True,
                        "output_files": current.get("output_files", []),
                        "metadata": current.get("metadata", {}),
                    }
                )
            else:
                self._emit(
                    {
                        "id": job_id,
                        "type": "error",
                        "ok": False,
                        "reason": current.get("error") or "Trabajo cancelado.",
                    }
                )
        except Exception as exc:  # noqa: BLE001 - se conserva el mensaje para el usuario del trabajo
            status = "cancelled" if token.is_cancelled else "failed"
            self.store.finish(job_id, status, error=str(exc))
            current = self.store.get_job(job_id) or {}
            self._emit(
                {
                    "id": job_id,
                    "type": "error",
                    "ok": False,
                    "reason": current.get("error") or str(exc),
                }
            )

    def wake(self) -> None:
        self._wake.set()

    def shutdown(self, interrupt_all: bool = False) -> None:
        self._stop.set()
        if interrupt_all:
            self.store.interrupt_unfinished()
        else:
            self.store.interrupt_unfinished(owner_pid=os.getpid())
        self._wake.set()
        if self._worker.is_alive() and self._worker is not threading.current_thread():
            self._worker.join(timeout=3)


def _process_exists(pid: int) -> bool:
    """Comprueba un proceso sin alterarlo.

    En Windows, ``os.kill(pid, 0)`` envía Ctrl+C en lugar de consultar, por lo
    que un segundo motor podía dar por muerto (o interrumpir) al que trabajaba.
    """
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except PermissionError:
            return True
        except OSError:
            return False
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    synchronize, access_denied, still_running = 0x00100000, 5, 0x102
    handle = kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        return ctypes.get_last_error() == access_denied
    try:
        return kernel32.WaitForSingleObject(handle, 0) == still_running
    finally:
        kernel32.CloseHandle(handle)


def recover_abandoned_jobs(store: JobStore) -> None:
    """Marca como interrumpidos los trabajos cuyo proceso propietario ya no existe."""
    # Un trabajo en espera con propietario depende de una clave que solo tenía ese proceso.
    unfinished = store.list_jobs(limit=500, status="running") + store.list_jobs(limit=500, status="queued")
    for job in unfinished:
        with closing(store._connect()) as connection:
            row = connection.execute("SELECT owner_pid FROM jobs WHERE id = ?", (job["id"],)).fetchone()
        owner_pid = row["owner_pid"] if row else None
        if owner_pid is None:
            continue
        if not _process_exists(int(owner_pid)):
            with closing(store._connect()) as connection:
                now = _now()
                connection.execute(
                    "UPDATE jobs SET status = 'interrupted', cancel_requested = 1, "
                    "error = 'Trabajo interrumpido porque el motor terminó inesperadamente.', "
                    "finished_at = ?, updated_at = ? WHERE id = ? AND status IN ('queued', 'running')",
                    (now, now, job["id"]),
                )
