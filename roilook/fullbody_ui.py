"""Preparation UI for a future GPU-backed whole-person video workflow."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import uuid

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from .library import app_data_dir


class FullBodyPanel(QWidget):
    def __init__(self, model_cache: Path, parent=None):
        super().__init__(parent)
        self.model_cache = model_cache
        self.worker: QProcess | None = None
        self.pending_action = ""
        self.result_dir: Path | None = None
        self.temp_root = app_data_dir() / "fullbody-temp"
        self.report_data: dict | None = None
        self.browse_buttons: list[QPushButton] = []
        layout = QVBoxLayout(self)
        note = QLabel(
            "เตรียมงานเปลี่ยนช่วงบน/ทั้งตัว: ตรวจท่าทางจากคลิปจริงและสร้างชุดไฟล์ในเครื่อง "
            "ขั้นตอนนี้ยังไม่แปลงคนและไม่ส่งข้อมูลออกอินเทอร์เน็ต (ยกเว้นดาวน์โหลดโมเดลตรวจท่าทางครั้งแรก)"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("คลิปต้นฉบับที่เห็นผู้ขาย")
        form.addRow("คลิปผู้ขาย", self._file_row(self.source_edit, self._choose_source))
        self.character_edit = QLineEdit()
        self.character_edit.setPlaceholderText("ภาพคาแรกเตอร์ที่เห็นเสื้อและแขน/ทั้งตัว")
        form.addRow("ภาพคาแรกเตอร์", self._file_row(self.character_edit, self._choose_character))
        self.mode = QComboBox()
        self.mode.addItem("ช่วงบนและแขน", "upper_body")
        self.mode.addItem("ทั้งตัวถึงข้อเท้า", "full_body")
        form.addRow("ขอบเขต", self.mode)
        self.destination_edit = QLineEdit(str(Path.home() / "Videos" / "RoiLook Studio" / "FullBody jobs"))
        form.addRow("เก็บชุดงานในเครื่อง", self._file_row(self.destination_edit, self._choose_destination))
        layout.addLayout(form)
        row = QHBoxLayout()
        self.analyze_button = QPushButton("ตรวจคลิปและท่าทาง")
        self.analyze_button.clicked.connect(lambda: self._start("analyze"))
        row.addWidget(self.analyze_button)
        self.bundle_button = QPushButton("สร้างชุดงานในเครื่อง")
        self.bundle_button.setEnabled(False)
        self.bundle_button.clicked.connect(lambda: self._start("bundle"))
        row.addWidget(self.bundle_button)
        layout.addLayout(row)
        self.status = QLabel("ยังไม่ได้ตรวจ • ต้องใช้ GPU และเอนจินเพิ่มเติมเพื่อสร้างคลิปทั้งตัว")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.preview = QLabel("ภาพตรวจท่าทางจะปรากฏที่นี่")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(210)
        self.preview.setStyleSheet("background: #e8edf6; border-radius: 6px;")
        layout.addWidget(self.preview)
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report)
        for widget in (self.source_edit, self.character_edit):
            widget.textChanged.connect(self._invalidate)
        self.mode.currentIndexChanged.connect(self._invalidate)

    def _file_row(self, edit: QLineEdit, callback) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(edit)
        button = QPushButton("เลือก…")
        button.clicked.connect(callback)
        self.browse_buttons.append(button)
        row.addWidget(button)
        return row

    def _choose_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "เลือกคลิปผู้ขาย", "", "Video (*.mp4 *.mov *.avi *.mkv)")
        if path:
            self.source_edit.setText(path)

    def _choose_character(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "เลือกภาพคาแรกเตอร์", "", "Image (*.png *.jpg *.jpeg *.webp)")
        if path:
            self.character_edit.setText(path)

    def _choose_destination(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "เลือกโฟลเดอร์เก็บชุดงาน")
        if path:
            self.destination_edit.setText(path)

    def _invalidate(self, *_args) -> None:
        self.report_data = None
        self.bundle_button.setEnabled(False)

    def _start(self, action: str) -> None:
        if self.worker and self.worker.state() != QProcess.ProcessState.NotRunning:
            return
        if not self.source_edit.text().strip() or not self.character_edit.text().strip():
            self.status.setText("เลือกคลิปผู้ขายและภาพคาแรกเตอร์ก่อน")
            return
        if action == "bundle" and not self.report_data:
            self.status.setText("ตรวจคลิปและท่าทางก่อนสร้างชุดงาน")
            return
        if action == "bundle" and not self.destination_edit.text().strip():
            self.status.setText("เลือกโฟลเดอร์เก็บชุดงานก่อน")
            return
        self.analyze_button.setEnabled(False)
        self.bundle_button.setEnabled(False)
        for widget in (self.source_edit, self.character_edit, self.destination_edit,
                       self.mode, *self.browse_buttons):
            widget.setEnabled(False)
        self.status.setText("กำลังตรวจข้อมูลในเครื่อง…" if action == "analyze" else "กำลังคัดลอกและตรวจ SHA-256 ของชุดงาน…")
        self.temp_root.mkdir(parents=True, exist_ok=True)
        self.result_dir = self.temp_root / ("job-" + uuid.uuid4().hex)
        self.result_dir.mkdir()
        self.pending_action = action
        self.worker = QProcess(self)
        self.worker.finished.connect(self._process_finished)
        self.worker.errorOccurred.connect(self._process_error)
        args = [
            "--action", action,
            "--source", self.source_edit.text().strip(),
            "--character", self.character_edit.text().strip(),
            "--mode", str(self.mode.currentData()),
            "--model-cache", str(self.model_cache),
            "--result-dir", str(self.result_dir),
            "--destination", self.destination_edit.text().strip() or str(self.temp_root),
        ]
        if getattr(sys, "frozen", False):
            self.worker.start(sys.executable, ["--fullbody-worker", *args])
        else:
            self.worker.start(sys.executable, ["-m", "roilook.fullbody_worker", *args])

    def _process_finished(self, code: int, _status) -> None:
        try:
            if self.result_dir is None:
                raise RuntimeError("ไม่พบโฟลเดอร์ผลตรวจ")
            result = json.loads((self.result_dir / "result.json").read_text(encoding="utf-8"))
            if code != 0 or "error" in result:
                raise RuntimeError(result.get("error", "ตัวตรวจท่าทางหยุดผิดปกติ"))
            if result.get("action") == "analyze":
                result["preview"] = (self.result_dir / "preview.jpg").read_bytes()
            self._completed(result)
        except Exception as exc:
            result_exists = self.result_dir is not None and (self.result_dir / "result.json").is_file()
            self._failed(str(exc) if result_exists else "ตัวตรวจท่าทางหยุดผิดปกติ")
        finally:
            self._cleanup_result_dir()
            self._finished()

    def _process_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart and self.result_dir:
            self._failed("เริ่มโปรเซสตรวจท่าทางไม่ได้")
            self._cleanup_result_dir()
            self._finished()

    def _cleanup_result_dir(self) -> None:
        if self.result_dir is None:
            return
        root = self.temp_root.resolve()
        target = self.result_dir.resolve()
        if target.is_relative_to(root) and target.name.startswith("job-") and target.is_dir():
            shutil.rmtree(target)
        self.result_dir = None

    def _completed(self, result: dict) -> None:
        if result["action"] == "bundle":
            self.status.setText("สร้างชุดงานในเครื่องแล้ว (ยังไม่ได้แปลงทั้งตัว): " + result["folder"])
            return
        report = result["report"]
        self.report_data = report if report["preflight_passed"] else None
        pixmap = QPixmap()
        pixmap.loadFromData(result["preview"])
        if not pixmap.isNull():
            self.preview.setPixmap(pixmap.scaledToWidth(min(1000, max(400, self.preview.width())), Qt.TransformationMode.SmoothTransformation))
        lines = [
            f"คลิป {report['video']['width']}×{report['video']['height']} • ประมาณ {report['video']['duration_seconds_estimate']} วินาที",
            f"พบคน {report['person_detected_frames']}/{report['sampled_frames']} เฟรมที่สุ่ม",
            f"เห็นแขนครบ {report['arms_visible_frames']} เฟรม • เห็นขาครบ {report['legs_visible_frames']} เฟรม",
            "ผลนี้ตรวจความพร้อมของข้อมูลเท่านั้น ยังไม่มีผลลัพธ์เปลี่ยนทั้งตัว",
        ]
        lines += ["ต้องแก้: " + message for message in report["errors"]]
        lines += ["ควรปรับ: " + message for message in report["warnings"]]
        self.report.setPlainText("\n".join(lines))
        self.status.setText("ข้อมูลผ่านการตรวจเบื้องต้น • ยังต้องทดสอบ GPU backend" if self.report_data else "ข้อมูลยังไม่ผ่านการตรวจเบื้องต้น")

    def _failed(self, message: str) -> None:
        if self.pending_action == "analyze":
            self.report_data = None
        self.status.setText("ตรวจหรือเตรียมชุดงานไม่สำเร็จ: " + message)

    def _finished(self) -> None:
        self.analyze_button.setEnabled(True)
        self.bundle_button.setEnabled(bool(self.report_data))
        for widget in (self.source_edit, self.character_edit, self.destination_edit,
                       self.mode, *self.browse_buttons):
            widget.setEnabled(True)

    def shutdown(self) -> None:
        if self.worker and self.worker.state() != QProcess.ProcessState.NotRunning:
            self.worker.terminate()
            if not self.worker.waitForFinished(3000):
                self.worker.kill()
                self.worker.waitForFinished(2000)
        self._cleanup_result_dir()
