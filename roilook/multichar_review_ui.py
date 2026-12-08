"""Frame-by-frame human review of each generated character."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QSlider, QVBoxLayout,
)

from .fullbody import _sha256
from .multichar_review import CHECKS, review_media, save_review


LABELS = {
    "face_hair": "ใบหน้าและผมต่อเนื่อง",
    "mouth_audio": "ปากตรงกับเสียง (ตรวจในไฟล์ MP4)",
    "hands_fingers": "มือและนิ้วไม่ผิดรูป",
    "product_text": "สินค้า โลโก้ และตัวอักษรถูกต้อง",
    "edges_scene": "ขอบตัว เสื้อ และฉากต่อเนื่อง",
    "flicker": "ภาพไม่กระพริบหรือกระโดด",
}


class MultiCharacterReviewDialog(QDialog):
    def __init__(self, job: Path, parent=None):
        super().__init__(parent)
        self.job = job.resolve(strict=True)
        self.source, self.videos, self.comparison = review_media(self.job)
        self.source_capture = cv2.VideoCapture(str(self.source))
        self.output_capture: cv2.VideoCapture | None = None
        self.fps = float(self.source_capture.get(cv2.CAP_PROP_FPS))
        self.frames = int(self.source_capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if not self.source_capture.isOpened() or self.fps <= 0 or self.frames < 1:
            self.source_capture.release()
            raise ValueError("เปิดคลิปต้นฉบับสำหรับตรวจไม่ได้")
        self.current_index = -1
        self.assessments = [{"checks": {key: False for key in CHECKS}, "notes": ""}
                            for _ in self.videos]
        self._load_previous_review()
        self.setWindowTitle("ตรวจผลหลายคาแรกเตอร์ก่อนส่งออก")
        self.resize(1180, 760)
        layout = QVBoxLayout(self)
        note = QLabel("เลื่อนทีละเฟรมและเปิด MP4 เพื่อฟังเสียงจริง ตรวจทุกตัวละครก่อนบันทึกผล")
        note.setWordWrap(True)
        layout.addWidget(note)
        select_row = QHBoxLayout()
        self.selector = QComboBox()
        for number in range(1, len(self.videos) + 1):
            self.selector.addItem(f"คาแรกเตอร์ {number}")
        select_row.addWidget(self.selector)
        audio_button = QPushButton("เปิด MP4 พร้อมเสียง")
        audio_button.clicked.connect(self._open_output)
        select_row.addWidget(audio_button)
        layout.addLayout(select_row)
        images = QHBoxLayout()
        self.source_image = QLabel("ต้นฉบับ")
        self.output_image = QLabel("ผลเรนเดอร์")
        for label in (self.source_image, self.output_image):
            label.setMinimumSize(430, 350)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet("background: #e8edf6; border-radius: 6px;")
            images.addWidget(label)
        layout.addLayout(images)
        timeline = QHBoxLayout()
        previous_button = QPushButton("◀ 1 เฟรม")
        previous_button.clicked.connect(lambda: self.slider.setValue(max(0, self.slider.value() - 1)))
        timeline.addWidget(previous_button)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.frames - 1)
        self.slider.valueChanged.connect(self._seek)
        timeline.addWidget(self.slider)
        self.play_button = QPushButton("เล่น")
        self.play_button.clicked.connect(self._toggle_play)
        timeline.addWidget(self.play_button)
        next_button = QPushButton("1 เฟรม ▶")
        next_button.clicked.connect(lambda: self.slider.setValue(min(self.frames - 1, self.slider.value() + 1)))
        timeline.addWidget(next_button)
        self.time_label = QLabel()
        timeline.addWidget(self.time_label)
        layout.addLayout(timeline)
        check_row = QGridLayout()
        self.checkboxes: dict[str, QCheckBox] = {}
        for position, key in enumerate(CHECKS):
            checkbox = QCheckBox(LABELS[key])
            self.checkboxes[key] = checkbox
            check_row.addWidget(checkbox, position // 3, position % 3)
        layout.addLayout(check_row)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("บันทึกเฟรมหรือปัญหาที่ต้องแก้")
        self.notes.setMaximumHeight(65)
        layout.addWidget(self.notes)
        bottom = QHBoxLayout()
        self.status = QLabel("ยังไม่บันทึกผลตรวจ")
        bottom.addWidget(self.status)
        bottom.addStretch()
        self.save_button = QPushButton("บันทึกผลตรวจทุกตัวละคร")
        self.save_button.clicked.connect(self._save)
        bottom.addWidget(self.save_button)
        layout.addLayout(bottom)
        self.timer = QTimer(self)
        self.timer.setInterval(max(33, round(1000 / self.fps)))
        self.timer.timeout.connect(self._advance)
        self.selector.currentIndexChanged.connect(self._switch)
        self._switch(0)

    def _load_previous_review(self) -> None:
        path = self.job / "review.json"
        if not path.is_file():
            return
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            entries = record.get("characters", [])
            if (record.get("comparison_sha256") ==
                    json.loads((self.job / "run-report.json").read_text(encoding="utf-8"))["comparison_sha256"]
                    and isinstance(entries, list) and len(entries) == len(self.videos)
                    and all(isinstance(item, dict) and item.get("sha256") == _sha256(video)
                            for item, video in zip(entries, self.videos))):
                self.assessments = [{"checks": item["checks"], "notes": item.get("notes", "")}
                                    for item in entries]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _switch(self, index: int) -> None:
        if index < 0:
            return
        if self.current_index >= 0:
            self._capture_assessment()
        if self.output_capture:
            self.output_capture.release()
        self.output_capture = cv2.VideoCapture(str(self.videos[index]))
        if not self.output_capture.isOpened():
            self.status.setText("เปิดผลคาแรกเตอร์นี้ไม่ได้")
            return
        self.current_index = index
        item = self.assessments[index]
        for key, checkbox in self.checkboxes.items():
            checkbox.setChecked(item["checks"].get(key, False))
        self.notes.setPlainText(item["notes"])
        self._seek(self.slider.value())

    def _capture_assessment(self) -> None:
        self.assessments[self.current_index] = {
            "checks": {key: widget.isChecked() for key, widget in self.checkboxes.items()},
            "notes": self.notes.toPlainText(),
        }

    @staticmethod
    def _show_frame(capture: cv2.VideoCapture, second: float, label: QLabel) -> None:
        capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
        ok, frame = capture.read()
        if not ok:
            label.setText("อ่านเฟรมนี้ไม่ได้")
            return
        height, width = frame.shape[:2]
        image = QImage(frame.data, width, height, frame.strides[0],
                       QImage.Format.Format_BGR888).copy()
        label.setPixmap(QPixmap.fromImage(image).scaled(
            label.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def _seek(self, frame_number: int) -> None:
        second = frame_number / self.fps
        self._show_frame(self.source_capture, second, self.source_image)
        if self.output_capture:
            self._show_frame(self.output_capture, second, self.output_image)
        self.time_label.setText(f"เฟรม {frame_number + 1}/{self.frames} • {second:.2f} วินาที")

    def _advance(self) -> None:
        if self.slider.value() >= self.frames - 1:
            self.timer.stop()
            self.play_button.setText("เล่น")
        else:
            self.slider.setValue(self.slider.value() + 1)

    def _toggle_play(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.play_button.setText("เล่น")
        else:
            if self.slider.value() >= self.frames - 1:
                self.slider.setValue(0)
            self.timer.start()
            self.play_button.setText("พัก")

    def _open_output(self) -> None:
        if self.current_index >= 0:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.videos[self.current_index])))

    def _save(self) -> None:
        self._capture_assessment()
        try:
            result = save_review(self.job, self.assessments)
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.setText("บันทึกผลตรวจไม่สำเร็จ: " + str(exc))
            return
        if result["status"] == "approved":
            self.status.setText("อนุมัติทุกคาแรกเตอร์แล้ว • ส่งออกได้")
        else:
            self.status.setText("บันทึกปัญหาแล้ว • แก้หรือเรนเดอร์ใหม่ก่อนส่งออก")

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.source_capture.release()
        if self.output_capture:
            self.output_capture.release()
        super().closeEvent(event)
