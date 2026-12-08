"""Thai preflight wizard for a local OBS rehearsal, with explicit limitations."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil

import cv2
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWizard, QWizardPage

from .engine import MODEL_SHA256
from .library import app_data_dir
from .obs import ObsClient


STEPS = [
    ("1. กล้องและไมค์", "อ่านภาพจากแหล่งที่เลือก และตรวจแหล่งไมค์ใน OBS"),
    ("2. AI, GPU และพื้นที่", "ตรวจโมเดลที่ดาวน์โหลดไว้ backend และพื้นที่ว่าง"),
    ("3. ใบหน้าและการเคลื่อนไหว", "ตรวจสถานะ AI; การหันหน้า พูด ยิ้ม และมือบังต้องดูด้วยคนจริง"),
    ("4. เสียงหนึ่งทาง", "ตรวจแหล่งไมค์ OBS ที่ไม่ปิดเสียงและค่าหน่วงเสียง"),
    ("5. OBS และภาพสะอาด", "ดึงภาพจาก source ของ OBS ที่มาจาก output AI"),
    ("6. เครือข่ายและปลายทาง", "ตรวจการเชื่อม OBS ในเครื่อง; ปลายทางสาธารณะยังไม่ตั้งค่า"),
    ("7. บันทึกทดสอบ", "ให้ OBS บันทึกสองวินาทีและตรวจไฟล์ที่เปิดได้"),
]


class CheckPage(QWizardPage):
    def __init__(self, owner: "PreflightWizard", index: int, title: str, description: str):
        super().__init__()
        self.owner = owner
        self.index = index
        self.setTitle(title)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(description))
        button = QPushButton("ตรวจขั้นตอนนี้")
        button.clicked.connect(self.run_check)
        layout.addWidget(button)
        self.result = QLabel("ยังไม่ตรวจ")
        self.result.setWordWrap(True)
        layout.addWidget(self.result)

    def run_check(self) -> None:
        try:
            level, detail = self.owner.check(self.index)
        except Exception as exc:
            level, detail = "ต้องแก้", str(exc)
        self.owner.results[self.index] = (level, detail)
        self.result.setText(f"{level}: {detail}")


class SummaryPage(QWizardPage):
    def __init__(self, owner: "PreflightWizard"):
        super().__init__()
        self.owner = owner
        self.setTitle("8. สรุปความพร้อม")
        layout = QVBoxLayout(self)
        self.text = QLabel()
        self.text.setWordWrap(True)
        layout.addWidget(self.text)

    def initializePage(self) -> None:
        lines = []
        for index, (title, _) in enumerate(STEPS):
            level, detail = self.owner.results.get(index, ("ยังไม่ตรวจ", "กดตรวจในขั้นตอนนั้น"))
            lines.append(f"{title}: {level} — {detail}")
        lines.append("การตรวจนี้รองรับการซ้อมบนเครื่อง ยังไม่ยืนยันไลฟ์สาธารณะหรือ lip sync กับคนพูดจริง")
        self.text.setText("\n".join(lines))


class PreflightWizard(QWizard):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.results: dict[int, tuple[str, str]] = {}
        self.setWindowTitle("ตรวจความพร้อมร้อยลุค Studio")
        self.resize(720, 500)
        for index, (title, description) in enumerate(STEPS):
            self.addPage(CheckPage(self, index, title, description))
        self.addPage(SummaryPage(self))
        final = QWizardPage()
        final.setTitle("9. เริ่มภาพสดด้วยตนเอง")
        layout = QVBoxLayout(final)
        layout.addWidget(QLabel("กด ‘เสร็จสิ้น’ เพื่อกลับแอป แล้วกด ‘เริ่มภาพสด’ เอง ขั้นตอนนี้ไม่สั่ง OBS ไลฟ์สาธารณะ"))
        self.addPage(final)

    def _obs(self) -> ObsClient:
        panel = self.window.obs_panel
        return ObsClient(panel.host.text().strip(), panel.port.value(), panel.password.text(), timeout=3)

    def check(self, index: int) -> tuple[str, str]:
        if index == 0:
            source = self.window.live_source.text().strip()
            capture = cv2.VideoCapture(int(source) if source.isdecimal() else source)
            try:
                ok, frame = capture.read() if capture.isOpened() else (False, None)
            finally:
                capture.release()
            if not ok:
                return "ต้องแก้", "เปิดกล้องหรือคลิปทดสอบไม่ได้"
            with self._obs() as obs:
                microphones = obs.microphone_inputs()
            if not microphones:
                return "ต้องแก้", "OBS ไม่พบแหล่งไมค์"
            scope = "คลิปจำลอง" if not source.isdecimal() else "กล้องจริง"
            return "ผ่าน", f"อ่านภาพ {frame.shape[1]}×{frame.shape[0]} จาก{scope}; OBS พบไมค์ {len(microphones)} แหล่ง"
        if index == 1:
            model = self.window.model_cache / "face_landmarker.float16.v1.task"
            if not model.is_file() or hashlib.sha256(model.read_bytes()).hexdigest() != MODEL_SHA256:
                return "ต้องแก้", "โมเดลตรวจใบหน้ายังไม่พร้อม"
            free_gb = shutil.disk_usage(app_data_dir()).free / 1024 ** 3
            if free_gb < 1:
                return "ต้องแก้", f"พื้นที่ว่าง {free_gb:.1f} GB ไม่พอ"
            return "ผ่าน", f"โมเดลถูกต้อง, CPU backend, พื้นที่ว่าง {free_gb:.1f} GB; GPU สดยังไม่ผ่านทดสอบ"
        if index == 2:
            status_path = (self.window.live_dir or Path("?")) / "status.json"
            if not status_path.is_file():
                return "ต้องแก้", "เริ่มภาพสดทดลองและดูพรีวิวก่อน"
            import json
            state = json.loads(status_path.read_text(encoding="utf-8"))
            if state.get("state") != "ready":
                return "ต้องแก้", f"AI สถานะ {state.get('state')}"
            return "ยังทดลอง", "เห็นใบหน้าจำลองแล้ว; ยังต้องทดสอบหันหน้า พูด ยิ้ม และมือบังกับคนจริง"
        if index == 3:
            name = self.window.obs_panel.mic.currentData()
            if not name:
                return "ต้องแก้", "เลือกไมค์ในแท็บ OBS และเสียงก่อน"
            with self._obs() as obs:
                health = obs.mic_path_health(name)
                offset = obs.request("GetInputAudioSyncOffset", {"inputName": name})["inputAudioSyncOffset"]
            if not health["single_path"]:
                return "ต้องแก้", f"มีไมค์ไม่ปิดเสียงหลายทาง: {health['unmuted_capture_inputs']}"
            return "ยังทดลอง", f"ไมค์ทางเดียว, offset {offset} ms; ยังต้องฟังเสียงสะท้อนและตรวจปากจริง"
        if index == 4:
            mode = self.window.live_format.currentData()
            name = "RoiLook Vertical" if mode == "vertical" else "RoiLook Horizontal"
            with self._obs() as obs:
                image = obs.screenshot(name)
            return ("ผ่าน", f"OBS ดึงภาพจาก {name} ได้ {len(image)} bytes") if len(image) > 1000 else ("ต้องแก้", "OBS ยังไม่เห็นภาพ AI")
        if index == 5:
            with self._obs() as obs:
                version = obs.request("GetVersion")["obsVersion"]
            return "ยังทดลอง", f"OBS {version} เชื่อมในเครื่องได้; ยังไม่ตรวจความเร็วอินเทอร์เน็ตหรือสิทธิ์ปลายทางสาธารณะ"
        if index == 6:
            with self._obs() as obs:
                path = obs.record_seconds(2, app_data_dir() / "obs-tests")
            return "ผ่าน", f"บันทึกและถอดรหัสได้: {path.name}"
        raise ValueError(index)
