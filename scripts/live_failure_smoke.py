"""Exercise the camera-start failure slate from the actual Qt live controls."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

from PIL import Image
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication, QMessageBox

from roilook.app import MainWindow


def main() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="roilook-camera-failure-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        app = QApplication([])
        window = MainWindow()
        old_warning = QMessageBox.warning
        QMessageBox.warning = lambda *_args, **_kwargs: None
        try:
            window.library.add(root / "assets/demo/portrait-2.png", "failure test", authorized=True)
            window._refresh_library()
            window.live_source.setText("99")
            window._start_live()
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and window.live_process.state() != QProcess.ProcessState.NotRunning:
                app.processEvents()
                time.sleep(0.05)
            app.processEvents()
            assert window.live_process.state() == QProcess.ProcessState.NotRunning
            assert "ไม่สำเร็จ" in window.live_status.text()
            assert not (window.live_dir / "original.jpg").exists()
            for name in ("output.jpg", "output-vertical.jpg", "output-horizontal.jpg"):
                with Image.open(window.live_dir / name) as image:
                    assert image.size[0] > 100
            print(json.dumps({"camera": "unavailable", "emergency": "slate in all OBS files", "raw_camera_file": False}))
        finally:
            QMessageBox.warning = old_warning
            window.close()


if __name__ == "__main__":
    main()
