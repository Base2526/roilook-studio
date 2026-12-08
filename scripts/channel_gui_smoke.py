"""Qt local-channel controls against OBS and a loopback RTMP test server."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtWidgets import QApplication

from roilook.app import MainWindow
from roilook.obs import ObsClient


def until(app, predicate, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.1)
    raise TimeoutError("channel UI timed out")


def main() -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    password = json.loads(Path(os.environ["ROILOOK_OBS_TEST_CONFIG"]).read_text(encoding="utf-8"))["server_password"]
    with tempfile.TemporaryDirectory(prefix="roilook-channel-ui-") as directory:
        os.environ["LOCALAPPDATA"] = directory
        app = QApplication([])
        window = MainWindow()
        panel = window.channel_panel
        try:
            window.obs_panel.password.setText(password)
            panel.name.setText("จงใจเสีย")
            panel.url.setText("rtmp://127.0.0.1:1999/failure")
            panel.add_channel()
            assert panel.table.rowCount() == 3
            panel.start_local_obs()
            assert panel.started_obs, panel.status.text()
            with ObsClient(password=password) as obs:
                until(app, lambda: obs.request("GetStreamStatus")["outputBytes"] > 10000, 15)
            panel.start_relays()
            assert panel.manager is not None, panel.status.text()
            until(app, lambda: [item["status"] for item in panel.manager.poll()][:2] == ["กำลังส่ง", "กำลังส่ง"], 30)
            statuses = panel.manager.poll()
            assert statuses[2]["status"] != "กำลังส่ง", statuses
            panel.refresh_status()
            assert panel.table.item(0, 1).text() in {"กำลังเชื่อม", "กำลังส่ง"}
            print(json.dumps({"ui_channels": 3, "valid_sending": 2, "bad_status": statuses[2]["status"], "persisted": panel.config_path.is_file()}, ensure_ascii=True))
        finally:
            window.close()
            with ObsClient(password=password) as obs:
                assert not obs.request("GetStreamStatus")["outputActive"]


if __name__ == "__main__":
    main()
