"""Local multi-destination test controls; no platform credentials or public start."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .channels import ChannelManager, _local_rtmp
from .library import app_data_dir


class ChannelPanel(QWidget):
    def __init__(self, obs_panel):
        super().__init__()
        self.obs_panel = obs_panel
        self.manager: ChannelManager | None = None
        self.started_obs = False
        self.previous_service: dict | None = None
        self.config_path = app_data_dir() / "test-channels.json"
        self.timer = QTimer(self)
        self.timer.setInterval(750)
        self.timer.timeout.connect(self.refresh_status)
        box = QVBoxLayout(self)
        note = QLabel("ปลายทางทดสอบในเครื่องเท่านั้น (127.0.0.1) • ต้องเปิด MediaMTX บนเครื่อง • ปุ่มนี้ไม่ส่งไลฟ์สาธารณะ")
        note.setWordWrap(True)
        box.addWidget(note)
        form = QFormLayout()
        self.source = QLineEdit("rtmp://127.0.0.1:1935/roilook")
        self.name = QLineEdit()
        self.url = QLineEdit()
        self.url.setPlaceholderText("rtmp://127.0.0.1:1935/channel-a")
        form.addRow("สัญญาณจาก OBS", self.source)
        form.addRow("ชื่อปลายทาง", self.name)
        form.addRow("RTMP ในเครื่อง", self.url)
        box.addLayout(form)
        row = QHBoxLayout()
        for label, handler in (
            ("เพิ่มปลายทาง", self.add_channel),
            ("ลบที่เลือก", self.remove_channel),
            ("เริ่มส่ง OBS เข้าเครื่องทดสอบ", self.start_local_obs),
            ("เริ่มกระจาย", self.start_relays),
            ("หยุดทดสอบ", self.stop_test),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            row.addWidget(button)
        box.addLayout(row)
        self.status = QLabel("ยังไม่เริ่ม")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["ปลายทาง", "สถานะ", "จำนวนครั้ง", "เฟรม/ไบต์ที่ส่ง"])
        self.table.horizontalHeader().setStretchLastSection(True)
        box.addWidget(self.table)
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            rows = data["destinations"]
        except (OSError, ValueError, KeyError):
            rows = [
                ["ทดสอบ A", "rtmp://127.0.0.1:1935/roilook-a"],
                ["ทดสอบ B", "rtmp://127.0.0.1:1935/roilook-b"],
            ]
        for name, url in rows:
            self._append(name, url)

    def _append(self, name: str, url: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, value in enumerate((name, "พร้อม", "0", "0 / 0")):
            self.table.setItem(row, col, QTableWidgetItem(value))
        self.table.item(row, 0).setData(256, url)

    def _destinations(self) -> list[tuple[str, str]]:
        return [(self.table.item(i, 0).text(), self.table.item(i, 0).data(256)) for i in range(self.table.rowCount())]

    def _save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.config_path.with_suffix(".tmp")
        temp.write_text(json.dumps({"version": 1, "destinations": self._destinations()}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.config_path)

    def add_channel(self) -> None:
        if self.manager:
            self.status.setText("หยุดทดสอบก่อนแก้ปลายทาง")
            return
        name, url = self.name.text().strip(), self.url.text().strip()
        try:
            if not name:
                raise ValueError("ตั้งชื่อปลายทาง")
            _local_rtmp(url)
            if url in [entry[1] for entry in self._destinations()]:
                raise ValueError("ปลายทางซ้ำ")
            self._append(name, url)
            self._save()
            self.status.setText(f"เพิ่มปลายทาง {name} แล้ว")
        except ValueError as exc:
            self.status.setText(str(exc))

    def remove_channel(self) -> None:
        if self.manager:
            self.status.setText("หยุดทดสอบก่อนแก้ปลายทาง")
            return
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self._save()

    def _server_ready(self) -> bool:
        with socket.socket() as sock:
            sock.settimeout(1)
            return sock.connect_ex(("127.0.0.1", 1935)) == 0

    def start_local_obs(self) -> None:
        try:
            _local_rtmp(self.source.text().strip())
            if not self._server_ready():
                raise RuntimeError("RTMP server ทดสอบยังไม่เปิดที่ 127.0.0.1:1935")
            with self.obs_panel._client() as obs:
                if obs.request("GetStreamStatus")["outputActive"]:
                    raise RuntimeError("OBS กำลังส่งอยู่แล้ว จึงไม่เปลี่ยนปลายทางให้โดยอัตโนมัติ")
                previous = obs.request("GetStreamServiceSettings")
                obs.request("SetStreamServiceSettings", {"streamServiceType": "rtmp_custom", "streamServiceSettings": {"server": self.source.text().strip(), "key": "", "use_auth": False}})
                try:
                    obs.request("StartStream")
                except Exception:
                    obs.request("SetStreamServiceSettings", previous)
                    raise
                self.previous_service = previous
                self.started_obs = True
                self.status.setText("OBS กำลังส่งเข้า RTMP server ในเครื่อง; รอข้อมูลก่อนเริ่มกระจาย")
        except Exception as exc:
            self.status.setText(f"เริ่ม OBS ทดสอบไม่ได้: {exc}")

    def start_relays(self) -> None:
        if self.manager:
            return
        try:
            if not self._server_ready():
                raise RuntimeError("RTMP server ทดสอบยังไม่เปิด")
            with self.obs_panel._client() as obs:
                stream = obs.request("GetStreamStatus")
            if not stream["outputActive"] or stream["outputBytes"] <= 0:
                raise RuntimeError("OBS ยังไม่ส่งข้อมูลเข้า RTMP server")
            manager = ChannelManager(self.source.text().strip(), self._destinations())
            manager.start()
            self.manager = manager
            self.timer.start()
            self.status.setText("กำลังกระจายสัญญาณทดสอบ; สถานะแต่ละปลายทางอัปเดตแยกกัน")
        except Exception as exc:
            self.status.setText(f"เริ่มกระจายไม่ได้: {exc}")

    def refresh_status(self) -> None:
        if not self.manager:
            return
        for row, item in enumerate(self.manager.poll()):
            for column, value in ((1, item["status"]), (2, str(item["attempts"])), (3, f"{item['frames_sent']} / {item['bytes_sent']}")):
                self.table.setItem(row, column, QTableWidgetItem(value))

    def stop_test(self) -> None:
        self.timer.stop()
        if self.manager:
            self.manager.stop()
            self.manager = None
        if self.started_obs:
            try:
                with self.obs_panel._client() as obs:
                    if obs.request("GetStreamStatus")["outputActive"]:
                        obs.request("StopStream")
                    deadline = time.monotonic() + 10
                    while obs.request("GetStreamStatus")["outputActive"] and time.monotonic() < deadline:
                        time.sleep(0.2)
                    if self.previous_service is not None:
                        obs.request("SetStreamServiceSettings", self.previous_service)
            except Exception as exc:
                self.status.setText(f"หยุด OBS ไม่ครบ: {exc}")
                return
            finally:
                self.started_obs = False
                self.previous_service = None
        self.status.setText("หยุดการทดสอบแล้ว")
        for row in range(self.table.rowCount()):
            self.table.setItem(row, 1, QTableWidgetItem("พร้อม"))

    def shutdown(self) -> None:
        self.stop_test()
