"""OBS control panel. All actions use OBS's supported WebSocket interface."""

from __future__ import annotations

from pathlib import Path
import time

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from .library import app_data_dir
from .obs import ObsClient


class RecordTask(QThread):
    recorded = Signal(str)
    failed = Signal(str)

    def __init__(self, host: str, port: int, password: str, folder: Path):
        super().__init__()
        self.host, self.port, self.password, self.folder = host, port, password, folder

    def run(self) -> None:
        try:
            with ObsClient(self.host, self.port, self.password) as obs:
                output = obs.record_seconds(3, self.folder)
            self.recorded.emit(str(output))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.password = ""


class MeterTask(QThread):
    level = Signal(float, float)

    def __init__(self, host: str, port: int, password: str, input_name: str):
        super().__init__()
        self.host, self.port, self.password, self.input_name = host, port, password, input_name
        self.running = True

    def run(self) -> None:
        try:
            with ObsClient(self.host, self.port, self.password, timeout=1, event_subscriptions=1 << 16) as obs:
                while self.running:
                    try:
                        kind, data = obs.recv_event()
                    except Exception:
                        break
                    if kind != "InputVolumeMeters":
                        continue
                    for item in data.get("inputs", []):
                        if item.get("inputName") == self.input_name:
                            channels = item.get("inputLevelsMul", [])
                            peak = max((channel[1] for channel in channels if len(channel) > 1), default=0.0)
                            self.level.emit(float(peak), time.monotonic())
        finally:
            self.password = ""

    def stop(self) -> None:
        self.running = False
        self.wait(1500)


class ObsPanel(QWidget):
    def __init__(self, live_dir, output_mode):
        super().__init__()
        self.live_dir = live_dir
        self.output_mode = output_mode
        self.record_task: RecordTask | None = None
        self.meter_task: MeterTask | None = None
        box = QVBoxLayout(self)
        box.addWidget(QLabel("OBS รับภาพ AI จากไฟล์ output เท่านั้น ไมค์เข้า OBS เพียงทางเดียว ไม่มีการเริ่มไลฟ์สาธารณะอัตโนมัติ"))
        form = QFormLayout()
        self.host = QLineEdit("127.0.0.1")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(4455)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("รหัส obs-websocket จาก OBS > Tools")
        self.mic = QComboBox()
        self.device = QComboBox()
        self.sync_ms = QSpinBox()
        self.sync_ms.setRange(-500, 2000)
        self.sync_ms.setSuffix(" ms")
        form.addRow("OBS host", self.host)
        form.addRow("OBS port", self.port)
        form.addRow("รหัสผ่าน", self.password)
        form.addRow("แหล่งไมค์ใน OBS", self.mic)
        form.addRow("ไมค์ที่ใช้", self.device)
        form.addRow("หน่วงเสียงเพื่อชดเชยภาพ", self.sync_ms)
        box.addLayout(form)
        buttons = QHBoxLayout()
        for label, action in (
            ("ตรวจ OBS", self.check_obs),
            ("เชื่อมภาพ AI สองสัดส่วน", self.attach_live),
            ("ใช้ไมค์และค่าหน่วง", self.apply_mic),
            ("บันทึกทดสอบ 3 วินาที", self.record_test),
        ):
            button = QPushButton(label)
            button.clicked.connect(action)
            buttons.addWidget(button)
        box.addLayout(buttons)
        self.status = QLabel("ยังไม่ตรวจ OBS")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.meter = QLabel("ระดับไมค์: ยังไม่ตรวจ")
        box.addWidget(self.meter)
        self.capture = QLabel("พรีวิวภาพที่ OBS รับจะปรากฏตรงนี้")
        self.capture.setMinimumHeight(220)
        box.addWidget(self.capture)
        box.addStretch()
        self.mic.currentIndexChanged.connect(self._load_devices)

    def _client(self) -> ObsClient:
        return ObsClient(self.host.text().strip(), self.port.value(), self.password.text(), timeout=3)

    def check_obs(self) -> None:
        try:
            with self._client() as obs:
                health = obs.health()
                current_mic = self.mic.currentData()
                self.mic.blockSignals(True)
                self.mic.clear()
                for item in obs.microphone_inputs():
                    self.mic.addItem(item["inputName"], item["inputName"])
                index = self.mic.findData(current_mic or "Mic/Aux")
                self.mic.setCurrentIndex(max(0, index))
                self.mic.blockSignals(False)
                self._load_devices(obs)
                self.status.setText(f"OBS {health['obs_version']} เชื่อมแล้ว • {health['fps']:.1f} FPS • CPU {health['cpu_percent']:.1f}% • บันทึก: {'อยู่' if health['recording'] else 'หยุด'}")
                self._start_meter()
        except Exception as exc:
            self.status.setText(f"เชื่อม OBS ไม่สำเร็จ: {exc}")

    def _load_devices(self, obs: ObsClient | None = None) -> None:
        if not isinstance(obs, ObsClient):
            obs = None
        input_name = self.mic.currentData()
        self.device.clear()
        if not input_name:
            return
        try:
            if obs is None:
                with self._client() as opened:
                    devices = opened.microphone_devices(input_name)
                    settings = opened.request("GetInputSettings", {"inputName": input_name})["inputSettings"]
            else:
                devices = obs.microphone_devices(input_name)
                settings = obs.request("GetInputSettings", {"inputName": input_name})["inputSettings"]
            for item in devices:
                if item["itemEnabled"]:
                    self.device.addItem(item["itemName"], item["itemValue"])
            self.device.setCurrentIndex(max(0, self.device.findData(settings.get("device_id", "default"))))
        except Exception as exc:
            self.status.setText(f"อ่านรายการไมค์ไม่สำเร็จ: {exc}")

    def _start_meter(self) -> None:
        if self.meter_task:
            self.meter_task.stop()
        if not self.mic.currentData():
            return
        task = MeterTask(self.host.text().strip(), self.port.value(), self.password.text(), self.mic.currentData())
        task.level.connect(lambda level, stamp: self.meter.setText(f"ระดับไมค์: {level * 100:.1f}% • รับสถานะเวลา {stamp:.3f} s (monotonic)"))
        self.meter_task = task
        task.start()

    def attach_live(self) -> None:
        directory = self.live_dir()
        if directory is None:
            self.status.setText("เริ่มภาพสดก่อนเชื่อมภาพเข้า OBS")
            return
        try:
            with self._client() as obs:
                obs.ensure_image_input("RoiLook 9x16", "RoiLook Vertical", directory / "output-vertical.jpg")
                obs.ensure_image_input("RoiLook 16x9", "RoiLook Horizontal", directory / "output-horizontal.jpg")
                mode = self.output_mode()
                scene = "RoiLook 9x16" if mode == "vertical" else "RoiLook 16x9"
                name = "RoiLook Vertical" if mode == "vertical" else "RoiLook Horizontal"
                obs.request("SetCurrentProgramScene", {"sceneName": scene})
                pixmap = QPixmap()
                pixmap.loadFromData(obs.screenshot(name))
                self.capture.setPixmap(pixmap.scaled(360, 220))
                self.status.setText(f"OBS รับภาพ AI แล้ว • ฉาก {scene} • พร้อมบันทึกทดสอบ")
        except Exception as exc:
            self.status.setText(f"เชื่อมภาพไม่สำเร็จ: {exc}")

    def apply_mic(self) -> None:
        input_name, device_id = self.mic.currentData(), self.device.currentData()
        if not input_name or not device_id:
            self.status.setText("เลือกแหล่งไมค์และอุปกรณ์ก่อน")
            return
        try:
            with self._client() as obs:
                obs.select_microphone(input_name, device_id)
                actual = obs.set_mic_sync(input_name, self.sync_ms.value())
                health = obs.mic_path_health(input_name)
                if health["single_path"]:
                    extra = f" • Desktop Audio เปิด: {', '.join(health['desktop_capture_inputs'])} (ตรวจเสียงซ้ำ)" if health["desktop_capture_inputs"] else ""
                    self.status.setText(f"ไมค์เข้า OBS หนึ่งทาง • หน่วงเสียง {actual} ms{extra}")
                else:
                    self.status.setText(f"พบไมค์ที่ไม่ปิดเสียงหลายทาง: {', '.join(health['unmuted_capture_inputs'])} • ตรวจเสียงซ้ำก่อนใช้จริง")
        except Exception as exc:
            self.status.setText(f"ตั้งไมค์ไม่สำเร็จ: {exc}")

    def record_test(self) -> None:
        if self.record_task and self.record_task.isRunning():
            return
        self.status.setText("OBS กำลังบันทึกทดสอบ 3 วินาที…")
        task = RecordTask(self.host.text().strip(), self.port.value(), self.password.text(), app_data_dir() / "obs-tests")
        task.recorded.connect(lambda path: self.status.setText(f"บันทึกทดสอบเสร็จ: {path}"))
        task.failed.connect(lambda error: self.status.setText(f"บันทึกทดสอบไม่สำเร็จ: {error}"))
        self.record_task = task
        task.start()

    def shutdown(self) -> None:
        if self.meter_task:
            self.meter_task.stop()
        if self.record_task and self.record_task.isRunning():
            self.record_task.wait(8000)
