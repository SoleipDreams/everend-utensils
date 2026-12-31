"""Herramientas que proponen antes de actuar: la propuesta no crea archivos ni pasa por el historial."""

import dataclasses
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.bridge.cli import BridgeServer
from src.core import plans
from src.core.operation_registry import OperationRegistry


class PlanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "informe.pdf"
        self.file.write_bytes(b"%PDF-1.4")

    def _request(self, planner, cancel=False):
        with patch.object(plans, "_planners", return_value={"extract_text": planner}):
            server = BridgeServer()
            events = []
            server.emit = events.append
            jobs = len(server._job_store.list_jobs(100))
            server.handle({"id": "p1", "command": "plan_operation", "operation_id": "extract_text", "input_files": [str(self.file)], "parameters": {"a": 1}})
            if cancel:
                server.handle({"id": "c1", "command": "cancel_operation", "request_id": "p1"})
            limit = time.time() + 10
            while not any(event["id"] == "p1" and event["type"] in {"result", "error"} for event in events) and time.time() < limit:
                time.sleep(0.01)
            self.assertEqual(len(server._job_store.list_jobs(100)), jobs)
            server.shutdown()
        return [event for event in events if event["id"] == "p1"]

    def test_the_proposal_arrives_with_its_progress(self):
        def planner(files, params, report, _token):
            report(50)
            return {"files": [path.name for path in files], "received": params}

        events = self._request(planner)
        self.assertEqual([event["type"] for event in events if event["type"] != "accepted"], ["progress", "result"])
        self.assertEqual(events[-1]["plan"], {"files": ["informe.pdf"], "received": {"a": 1}})

    def test_it_can_be_cancelled(self):
        def planner(_files, _params, _report, token):
            while not token.is_cancelled:
                time.sleep(0.01)
            return {}

        self.assertEqual(self._request(planner, cancel=True)[-1]["type"], "error")

    def test_every_tool_with_review_has_a_planner(self):
        declared = {definition.operation_id for definition in OperationRegistry.all() if definition.review}
        self.assertEqual(declared, set(plans._planners()))
        self.assertIn("review", {field.name for field in dataclasses.fields(OperationRegistry.get("extract_text"))})


if __name__ == "__main__":
    unittest.main()
