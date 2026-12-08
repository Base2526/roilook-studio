"""Real Qt controls -> live worker -> product card output."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtWidgets import QApplication

from roilook.app import MainWindow


def until(app: QApplication, predicate, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.05)
    raise TimeoutError("commerce UI timed out")


def main() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="roilook-commerce-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        app = QApplication([])
        window = MainWindow()
        try:
            window.library.add(root / "assets/demo/portrait-2.png", "seller", authorized=True)
            window._refresh_library()
            window.live_source.setText(str(root / "assets/demo/source-with-audio.mp4"))
            panel = window.commerce_panel
            panel.name.setText("สินค้าทดสอบ")
            panel.price.setText("199 บาท")
            panel.call_to_action.setText("สั่งซื้อเลย")
            panel.add_product()
            assert panel.items.count() == 1
            panel.teleprompter.setPlainText("บทพูดสำหรับทดสอบ")
            panel.items.setCurrentRow(0)
            panel.apply_product()
            window._start_live()
            until(app, lambda: window.live_status.text().startswith("ready"), 20)
            control = json.loads(window.live_control.read_text(encoding="utf-8"))
            assert control["product"]["name"] == "สินค้าทดสอบ"
            assert json.loads((window.live_dir / "status.json").read_text(encoding="utf-8"))["product"] == "สินค้าทดสอบ"
            assert (window.live_dir / "output-vertical.jpg").stat().st_size > 1000
            assert (window.live_dir / "output-horizontal.jpg").stat().st_size > 1000
            assert (Path(directory) / "RoiLook Studio/teleprompter.txt").read_text(encoding="utf-8") == "บทพูดสำหรับทดสอบ"
            print(json.dumps({"products": 1, "control": "applied", "vertical": "written", "horizontal": "written", "teleprompter": "saved"}))
        finally:
            window.close()


if __name__ == "__main__":
    main()
