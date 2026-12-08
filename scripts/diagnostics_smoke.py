"""Qt diagnostics and synthetic CPU benchmark with sanitized export."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtWidgets import QApplication, QFileDialog

from roilook.app import MainWindow


def until(app: QApplication, predicate, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.05)
    raise TimeoutError("diagnostics timed out")


def main() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="roilook-diagnostics-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        app = QApplication([])
        window = MainWindow()
        window.output_edit.setText(str(Path(directory) / "outputs"))
        window.model_cache = root / ".roilook/models"
        panel = window.diagnostics_panel
        old_dialog = QFileDialog.getSaveFileName
        try:
            panel._start("environment")
            until(app, lambda: "environment" in panel.results and not panel.worker.isRunning(), 30)
            panel._start("benchmark")
            until(app, lambda: "benchmark" in panel.results, 30)
            QFileDialog.getSaveFileName = lambda *_args, **_kwargs: (str(Path(directory) / "diagnostics.json"), "JSON")
            panel.export_report()
            report = json.loads((Path(directory) / "diagnostics.json").read_text(encoding="utf-8"))
            assert report["benchmark"]["frames"] == 10
            assert report["benchmark"]["inference_fps"] > 0
            assert "camera_indices_working" in report["environment"]
            serialized = json.dumps(report).lower()
            assert all(secret not in serialized for secret in ("password", "stream_key", "face_image", "audio_samples"))
            print(json.dumps({"cpu_fps": report["benchmark"]["inference_fps"], "mean_ms": report["benchmark"]["mean_inference_ms"], "cameras": report["environment"]["camera_indices_working"], "gpu": report["environment"]["gpu_names"], "export": "sanitized"}))
        finally:
            QFileDialog.getSaveFileName = old_dialog
            window.close()


if __name__ == "__main__":
    main()
