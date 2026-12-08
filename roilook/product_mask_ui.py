"""Local polygon keyframe editor for keeping the original product pixels."""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QSlider,
    QVBoxLayout, QWidget,
)


class PolygonCanvas(QWidget):
    points_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 330)
        self.frame = None
        self.points: list[list[int]] = []

    def set_frame(self, frame) -> None:
        self.frame = frame
        self.update()

    def set_points(self, points: list[list[int]]) -> None:
        self.points = [list(point) for point in points]
        self.points_changed.emit(len(self.points))
        self.update()

    def _image_rect(self) -> QRectF:
        if self.frame is None:
            return QRectF()
        height, width = self.frame.shape[:2]
        scale = min(self.width() / width, self.height() / height)
        image_width, image_height = width * scale, height * scale
        return QRectF((self.width() - image_width) / 2,
                      (self.height() - image_height) / 2,
                      image_width, image_height)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(20, 23, 30))
        if self.frame is None:
            return
        height, width = self.frame.shape[:2]
        image = QImage(self.frame.data, width, height, self.frame.strides[0],
                       QImage.Format.Format_BGR888)
        rect = self._image_rect()
        painter.drawImage(rect, image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(255, 70, 40), 3))
        mapped = [QPointF(rect.left() + x * rect.width() / width,
                          rect.top() + y * rect.height() / height)
                  for x, y in self.points]
        for first, second in zip(mapped, mapped[1:]):
            painter.drawLine(first, second)
        if len(mapped) >= 3:
            painter.drawLine(mapped[-1], mapped[0])
        painter.setBrush(QColor(255, 240, 50))
        for point in mapped:
            painter.drawEllipse(point, 5, 5)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.frame is None or event.button() != Qt.MouseButton.LeftButton:
            return
        rect = self._image_rect()
        if not rect.contains(event.position()) or len(self.points) >= 24:
            return
        height, width = self.frame.shape[:2]
        x = min(width - 1, max(0, round((event.position().x() - rect.left()) * width / rect.width())))
        y = min(height - 1, max(0, round((event.position().y() - rect.top()) * height / rect.height())))
        self.points.append([x, y])
        self.points_changed.emit(len(self.points))
        self.update()


class ProductMaskEditor(QDialog):
    def __init__(self, source: Path, output: Path, parent=None):
        super().__init__(parent)
        self.source = source.resolve(strict=True)
        self.output = output.resolve()
        self.capture = cv2.VideoCapture(str(self.source))
        self.fps = float(self.capture.get(cv2.CAP_PROP_FPS))
        self.count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if not self.capture.isOpened() or self.fps <= 0 or self.count < 1:
            self.capture.release()
            raise ValueError("เปิดคลิปเพื่อวาดขอบสินค้าไม่ได้")
        self.keyframes: list[dict] = []
        self._load_existing()
        self.setWindowTitle("วาดขอบสินค้าเพื่อรักษาภาพจริง")
        self.resize(960, 700)
        layout = QVBoxLayout(self)
        note = QLabel("คลิกเรียงรอบสินค้าอย่างน้อย 3 จุด • ทุก keyframe ใช้จำนวนจุดเท่ากัน • รวมมือที่บังสินค้าเมื่อจำเป็น")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.canvas = PolygonCanvas(self)
        layout.addWidget(self.canvas, 1)
        timeline = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.count - 1)
        self.slider.valueChanged.connect(self._seek)
        timeline.addWidget(self.slider)
        self.time_label = QLabel()
        timeline.addWidget(self.time_label)
        layout.addLayout(timeline)
        actions = QHBoxLayout()
        self.clear_button = QPushButton("ล้างจุด")
        self.clear_button.clicked.connect(lambda: self.canvas.set_points([]))
        actions.addWidget(self.clear_button)
        self.add_button = QPushButton("บันทึก keyframe นี้")
        self.add_button.clicked.connect(self._add)
        actions.addWidget(self.add_button)
        self.delete_button = QPushButton("ลบ keyframe ที่เลือก")
        self.delete_button.clicked.connect(self._delete)
        actions.addWidget(self.delete_button)
        layout.addLayout(actions)
        self.keyframe_list = QListWidget()
        self.keyframe_list.setMaximumHeight(90)
        self.keyframe_list.currentRowChanged.connect(self._select_keyframe)
        layout.addWidget(self.keyframe_list)
        self.status = QLabel("เลือกช่วงเวลาแล้ววาดขอบสินค้า")
        layout.addWidget(self.status)
        save = QPushButton("บันทึกไฟล์กรอบสินค้า")
        save.clicked.connect(self._save)
        layout.addWidget(save)
        self._refresh_list()
        self._seek(0)

    def _load_existing(self) -> None:
        if not self.output.is_file():
            return
        try:
            items = json.loads(self.output.read_text(encoding="utf-8"))
            if isinstance(items, list):
                self.keyframes = [item for item in items if isinstance(item, dict)
                                  and "second" in item and "polygon" in item]
        except (OSError, ValueError):
            self.keyframes = []

    def _seek(self, frame_index: int) -> None:
        self.capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ok, frame = self.capture.read()
        if ok:
            self.canvas.set_frame(frame)
        self.time_label.setText(f"{frame_index / self.fps:.2f} วินาที • เฟรม {frame_index + 1}/{self.count}")

    def _refresh_list(self) -> None:
        self.keyframe_list.blockSignals(True)
        self.keyframe_list.clear()
        for item in self.keyframes:
            self.keyframe_list.addItem(f"{item['second']:.2f} วินาที • {len(item['polygon'])} จุด")
        self.keyframe_list.blockSignals(False)

    def _select_keyframe(self, index: int) -> None:
        if 0 <= index < len(self.keyframes):
            item = self.keyframes[index]
            self.slider.setValue(min(self.count - 1, round(item["second"] * self.fps)))
            self.canvas.set_points(item["polygon"])

    def _add(self) -> None:
        polygon = [point[:] for point in self.canvas.points]
        if not 3 <= len(polygon) <= 24:
            self.status.setText("วาดอย่างน้อย 3 จุดและไม่เกิน 24 จุด")
            return
        if self.keyframes and len(polygon) != len(self.keyframes[0]["polygon"]):
            self.status.setText("จำนวนจุดต้องเท่ากับ keyframe แรก เพื่อเลื่อนรูปตามเวลา")
            return
        second = round(self.slider.value() / self.fps, 4)
        self.keyframes = [item for item in self.keyframes
                          if abs(item["second"] - second) >= .5 / self.fps]
        self.keyframes.append({"second": second, "polygon": polygon})
        self.keyframes.sort(key=lambda item: item["second"])
        self._refresh_list()
        self.status.setText(f"บันทึก keyframe ที่ {second:.2f} วินาทีแล้ว")

    def _delete(self) -> None:
        index = self.keyframe_list.currentRow()
        if 0 <= index < len(self.keyframes):
            self.keyframes.pop(index)
            self._refresh_list()
            self.status.setText("ลบ keyframe แล้ว")

    def _save(self) -> None:
        if not self.keyframes:
            self.status.setText("ต้องบันทึก keyframe อย่างน้อยหนึ่งตำแหน่ง")
            return
        self.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.output.with_suffix(".partial.json")
        try:
            temporary.write_text(json.dumps(self.keyframes, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
            os.replace(temporary, self.output)
        finally:
            temporary.unlink(missing_ok=True)
        self.accept()

    def closeEvent(self, event) -> None:
        self.capture.release()
        super().closeEvent(event)
