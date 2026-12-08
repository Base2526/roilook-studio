"""Exercise the real Thai UI through preview, approval, batch, and reopen."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from roilook.app import MainWindow


def wait_for(app: QApplication, predicate, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.03)
    raise TimeoutError("UI operation timed out")


def main() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="roilook-ui-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        app = QApplication([])
        window = MainWindow()
        window.library.add(root / "assets/demo/portrait-2.png", "ตัวอย่าง UI", authorized=True)
        window._refresh_library()
        window.input_edit.setText(str(root / "assets/demo/source-with-audio.mp4"))
        window.output_edit.setText(str(Path(directory) / "exports"))
        window.batch_characters.item(0).setCheckState(Qt.CheckState.Checked)
        window._start_preview()
        wait_for(app, lambda: window.preview_accepted.isEnabled(), 20)
        window.preview_accepted.setChecked(True)
        assert window.start_button.isEnabled()
        window._start_batch()
        wait_for(app, lambda: window.batch_process is not None and window.batch_process.state().name == "NotRunning", 30)
        data = json.loads(window.manifest_path.read_text(encoding="utf-8"))
        assert data["jobs"][0]["status"] == "completed", data
        output = Path(data["jobs"][0]["output"])
        assert output.is_file()
        window.close()
        reopened = MainWindow()
        assert reopened.jobs_table.rowCount() == 1
        assert reopened.manifest_path == window.manifest_path
        reopened.close()
        print(json.dumps({"preview": "approved", "batch": "completed", "reopen": "restored", "output_bytes": output.stat().st_size}))


if __name__ == "__main__":
    main()
