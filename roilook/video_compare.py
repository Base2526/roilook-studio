"""Side-by-side review of an actual exported MP4 against its source."""

from __future__ import annotations

from pathlib import Path

import cv2

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout


class VideoCompareDialog(QDialog):
    def __init__(self, source: Path, output: Path, parent=None):
        super().__init__(parent)
        self.source = source.resolve(strict=True)
        self.output = output.resolve(strict=True)
        self.source_capture = cv2.VideoCapture(str(self.source))
        self.output_capture = cv2.VideoCapture(str(self.output))
        if not self.source_capture.isOpened() or not self.output_capture.isOpened():
            self.source_capture.release()
            self.output_capture.release()
            raise ValueError("เปิดคลิปต้นฉบับหรือผลลัพธ์ไม่ได้")
        self.duration_ms = min(self._duration(self.source_capture), self._duration(self.output_capture))
        if self.duration_ms <= 0:
            self.source_capture.release()
            self.output_capture.release()
            raise ValueError("คลิปไม่มีข้อมูล FPS หรือเฟรมที่ตรวจได้")
        self.setWindowTitle("ตรวจผลลัพธ์ก่อน/หลัง — เปลี่ยนเฉพาะใบหน้า")
        self.resize(1100, 700)
        layout = QVBoxLayout(self)
        note = QLabel("เลื่อนเวลาเพื่อเทียบคลิปต้นฉบับกับ MP4 ที่สร้างจริง • รุ่นนี้เปลี่ยนเฉพาะใบหน้า ผม เสื้อ และรูปร่างยังเป็นต้นฉบับ")
        note.setWordWrap(True)
        layout.addWidget(note)
        images = QHBoxLayout()
        self.source_image = QLabel("คลิปต้นฉบับ")
        self.output_image = QLabel("ผลลัพธ์ AI")
        for label in (self.source_image, self.output_image):
            label.setMinimumSize(440, 420)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet("background: #e8edf6; border-radius: 6px;")
            images.addWidget(label)
        layout.addLayout(images)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.duration_ms)
        self.slider.valueChanged.connect(self.seek)
        layout.addWidget(self.slider)
        controls = QHBoxLayout()
        self.play_button = QPushButton("เล่น")
        self.play_button.clicked.connect(self.toggle_play)
        controls.addWidget(self.play_button)
        self.time_label = QLabel()
        controls.addWidget(self.time_label)
        controls.addStretch()
        controls.addWidget(QLabel("พรีวิวนี้ไม่มีเสียง; เปิด MP4 เพื่อตรวจเสียงจริง"))
        open_button = QPushButton("เปิด MP4")
        open_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output))))
        controls.addWidget(open_button)
        layout.addLayout(controls)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._advance)
        self.seek(0)

    @staticmethod
    def _duration(capture: cv2.VideoCapture) -> int:
        fps = capture.get(cv2.CAP_PROP_FPS)
        frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        return round(frames / fps * 1000) if fps > 0 and frames > 0 else 0

    @staticmethod
    def _frame(capture: cv2.VideoCapture, at_ms: int, label: QLabel) -> None:
        capture.set(cv2.CAP_PROP_POS_MSEC, at_ms)
        ok, frame = capture.read()
        if not ok:
            label.setText("อ่านเฟรมนี้ไม่ได้")
            return
        height, width = frame.shape[:2]
        image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888).copy()
        label.setPixmap(QPixmap.fromImage(image).scaled(
            label.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def seek(self, at_ms: int) -> None:
        frame_ms = min(at_ms, self.duration_ms - 1)
        self._frame(self.source_capture, frame_ms, self.source_image)
        self._frame(self.output_capture, frame_ms, self.output_image)
        self.time_label.setText(f"{at_ms / 1000:.1f} / {self.duration_ms / 1000:.1f} วินาที")

    def toggle_play(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.play_button.setText("เล่น")
        else:
            if self.slider.value() >= self.duration_ms - 100:
                self.slider.setValue(0)
            self.timer.start()
            self.play_button.setText("พัก")

    def _advance(self) -> None:
        next_ms = min(self.duration_ms - 1, self.slider.value() + 100)
        if next_ms <= self.slider.value():
            self.toggle_play()
        else:
            self.slider.setValue(next_ms)

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.source_capture.release()
        self.output_capture.release()
        super().closeEvent(event)
