"""Exercise OBS connection and recording from the real Qt controls."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from roilook.app import MainWindow
from roilook.media import verify_video
from roilook.obs import ObsClient
from roilook.preflight import PreflightWizard


def until(app: QApplication, predicate, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.05)
    raise TimeoutError("UI action timed out")


def main() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    root = Path(__file__).resolve().parent.parent
    config = json.loads(Path(os.environ["ROILOOK_OBS_TEST_CONFIG"]).read_text(encoding="utf-8"))
    password = config["server_password"]
    with ObsClient(password=password) as obs:
        old_offset = obs.request("GetInputAudioSyncOffset", {"inputName": "Mic/Aux"})["inputAudioSyncOffset"]
        old_device = obs.request("GetInputSettings", {"inputName": "Mic/Aux"})["inputSettings"]["device_id"]
    with tempfile.TemporaryDirectory(prefix="roilook-obs-ui-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        app = QApplication([])
        font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/LeelawUI.ttf"
        if font.is_file():
            QFontDatabase.addApplicationFont(str(font))
        app.setFont(QFont("Leelawadee UI", 10))
        window = MainWindow()
        try:
            window.library.add(root / "assets/demo/portrait-2.png", "OBS ตัวอย่าง", authorized=True)
            window._refresh_library()
            window.live_source.setText(str(root / "assets/demo/source-with-audio.mp4"))
            panel = window.obs_panel
            panel.password.setText(password)
            panel.check_obs()
            assert "เชื่อมแล้ว" in panel.status.text(), panel.status.text()
            window._start_live()
            until(app, lambda: window.live_status.text().startswith("ready"), 20)
            panel.attach_live()
            assert "รับภาพ AI แล้ว" in panel.status.text(), panel.status.text()
            panel.sync_ms.setValue(80)
            panel.apply_mic()
            assert "หนึ่งทาง" in panel.status.text(), panel.status.text()
            panel.record_test()
            until(app, lambda: panel.record_task is not None and not panel.record_task.isRunning(), 20)
            app.processEvents()
            assert "บันทึกทดสอบเสร็จ" in panel.status.text(), panel.status.text()
            recording = next((Path(directory) / "RoiLook Studio/obs-tests").glob("*.mp4"))
            assert verify_video(recording)
            wizard = PreflightWizard(window)
            checked = [wizard.check(index)[0] for index in range(7)]
            assert checked == ["ผ่าน", "ผ่าน", "ยังทดลอง", "ยังทดลอง", "ผ่าน", "ยังทดลอง", "ผ่าน"], checked
            window._pause_live()
            until(app, lambda: window.live_status.text().startswith("paused"), 10)
            print(json.dumps({"ui": "OBS connected", "mic": "single path", "sync_ms": 80, "recording_bytes": recording.stat().st_size, "preflight": checked, "emergency": "paused"}, ensure_ascii=True))
        finally:
            window.close()
            with ObsClient(password=password) as obs:
                obs.request("SetInputAudioSyncOffset", {"inputName": "Mic/Aux", "inputAudioSyncOffset": old_offset})
                obs.request("SetInputSettings", {"inputName": "Mic/Aux", "inputSettings": {"device_id": old_device}, "overlay": True})


if __name__ == "__main__":
    main()
