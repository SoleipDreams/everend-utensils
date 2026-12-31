"""Page previews in a process of their own.

PyMuPDF cannot be used from several threads and an export can take minutes, so previews are drawn by a
child process that keeps the documents open. The bridge only queues requests and forwards the answers.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import traceback
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from .protocol import request_id, response


_IDLE_SECONDS = 300  # The documents in memory are released when nobody asks for previews any more.
_TIME_LIMIT = 60  # A page that takes longer is given up, so it does not hold up the next ones.


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--preview-worker"]
    return [sys.executable, "-m", "src.bridge.cli", "--preview-worker"]


class PreviewQueue:
    """Sends one request at a time to the worker. Only the newest one of each document waits."""

    def __init__(self, emit: Callable[[dict[str, Any]], None]) -> None:
        self._emit = emit
        self._waiting: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._changed = threading.Condition()
        self._process: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def submit(self, payload: dict[str, Any]) -> None:
        document = os.path.normcase(os.path.abspath(str(payload.get("input_file", ""))))
        with self._changed:
            older = self._waiting.pop(document, None)
            self._waiting[document] = payload
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="everend-previews", daemon=True)
                self._thread.start()
            self._changed.notify()
        if older is not None:
            self._emit(response(request_id(older), type="error", ok=False, code="superseded", reason="Hay una vista previa más reciente."))

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._waiting.clear()
            self._changed.notify()
            process = self._process
        if process is not None:
            process.kill()

    def _run(self) -> None:
        while True:
            with self._changed:
                if not self._changed.wait_for(lambda: self._waiting or self._closed, timeout=_IDLE_SECONDS) or self._closed:
                    self._stop_worker()
                    self._thread = None
                    return
                payload = self._waiting.popitem(last=False)[1]
            try:
                reply = self._ask(payload)
            except Exception as exc:  # noqa: BLE001 - a broken worker is replaced by the next request
                self._stop_worker()
                reply = response(request_id(payload), type="error", ok=False, reason=f"No se pudo generar la vista previa: {exc}")
            if not self._closed:
                self._emit(reply)

    def _ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        process = self._process
        if process is None or process.poll() is not None:
            self._stop_worker()
            process = subprocess.Popen(
                worker_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            with self._changed:
                self._process = process
                if self._closed:
                    process.kill()
        limit = threading.Timer(_TIME_LIMIT, process.kill)
        limit.daemon = True
        limit.start()
        try:
            process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
        finally:
            limit.cancel()
        if not line:
            raise RuntimeError("el proceso que la dibuja se cerró o tardó demasiado.")
        return json.loads(line)

    def _stop_worker(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.wait(timeout=5)
            with contextlib.suppress(OSError):
                process.stdin.close()
            process.stdout.close()


def main() -> None:
    """Read requests from the standard input and answer each one in a line, until the bridge closes it."""
    from ..processors.pdf_preview import PagePreviewer

    # Whatever a library prints must not end up among the answers.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    sys.stdin.reconfigure(encoding="utf-8")
    previewer = PagePreviewer()
    for line in sys.stdin:
        payload = json.loads(line)
        try:
            with contextlib.redirect_stdout(sys.stderr):
                preview = previewer.render(
                    Path(str(payload.get("input_file", ""))), str(payload.get("page_id", "")), dict(payload.get("manifest") or {}),
                    float(payload.get("scale") or 1), str(payload.get("password", "")),
                )
            reply = response(request_id(payload), type="result", ok=True, preview=preview)
        except Exception as exc:  # noqa: BLE001 - protocol errors must be serializable
            if not isinstance(exc, (ValueError, OSError)):  # Those only tell the person what cannot be done.
                traceback.print_exc(file=sys.stderr)
            reply = response(request_id(payload), type="error", ok=False, reason=str(exc))
        answers.write(json.dumps(reply, ensure_ascii=False, default=str) + "\n")
        answers.flush()
