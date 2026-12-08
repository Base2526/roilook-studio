"""Thai diagnostics UI; checks run outside the GUI thread."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton, QTextEdit, QVBoxLayout, QWidget

from .diagnostics import benchmark_demo, probe_environment
from .library import app_data_dir


class DiagnosticsWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, mode: str, output_dir: Path, model_cache: Path, source: Path, character: Path):
        super().__init__()
        self.mode = mode
        self.output_dir = output_dir
        self.model_cache = model_cache
        self.source = source
        self.character = character

    def run(self) -> None:
        try:
            if self.mode == "environment":
                result = probe_environment(app_data_dir(), self.output_dir)
            else:
                result = benchmark_demo(self.source, self.character, self.model_cache)
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class DiagnosticsPanel(QWidget):
    def __init__(self, window, source: Path, character: Path):
        super().__init__()
        self.window = window
        self.source = source
        self.character = character
        self.worker: DiagnosticsWorker | None = None
        self.results: dict = {}
        box = QVBoxLayout(self)
        explanation = QLabel("ตรวจฮาร์ดแวร์/OBS ในเครื่อง และวัดความเร็ว AI กับคลิปสังเคราะห์ 512×512 ผลนี้ไม่ใช่ FPS กล้องจริง ข้อมูลส่งออกไม่มีภาพ เสียง รหัสผ่าน หรือ stream key")
        explanation.setWordWrap(True)
        box.addWidget(explanation)
        self.environment_button = QPushButton("ตรวจเครื่องและ OBS")
        self.environment_button.clicked.connect(lambda: self._start("environment"))
        box.addWidget(self.environment_button)
        self.benchmark_button = QPushButton("ทดสอบ AI กับคลิปสั้น")
        self.benchmark_button.clicked.connect(lambda: self._start("benchmark"))
        box.addWidget(self.benchmark_button)
        self.export_button = QPushButton("ส่งออกรายงาน JSON")
        self.export_button.clicked.connect(self.export_report)
        box.addWidget(self.export_button)
        self.status = QLabel("ยังไม่ได้ตรวจ")
        box.addWidget(self.status)
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        box.addWidget(self.report)

    def _start(self, mode: str) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.environment_button.setEnabled(False)
        self.benchmark_button.setEnabled(False)
        self.status.setText("กำลังตรวจ…")
        self.worker = DiagnosticsWorker(mode, Path(self.window.output_edit.text()), self.window.model_cache, self.source, self.character)
        self.worker.completed.connect(lambda result, current_mode=mode: self._complete(current_mode, result))
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _complete(self, mode: str, result: dict) -> None:
        self.results[mode] = result
        self.report.setPlainText(json.dumps(self.results, ensure_ascii=False, indent=2))
        self.status.setText("ตรวจเสร็จแล้ว")

    def _failed(self, message: str) -> None:
        self.status.setText(f"ตรวจไม่สำเร็จ: {message}")

    def _finished(self) -> None:
        self.environment_button.setEnabled(True)
        self.benchmark_button.setEnabled(True)

    def export_report(self) -> None:
        if not self.results:
            self.status.setText("ตรวจเครื่องหรือ AI ก่อนส่งออก")
            return
        path, _ = QFileDialog.getSaveFileName(self, "ส่งออกรายงาน", "RoiLook-diagnostics.json", "JSON (*.json)")
        if not path:
            return
        Path(path).write_text(json.dumps(self.results, ensure_ascii=False, indent=2), encoding="utf-8")
        self.status.setText("ส่งออกรายงานแล้ว")

    def shutdown(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.wait(15000)
