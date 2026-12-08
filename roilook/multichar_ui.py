"""Source UI for preparing and rendering offline multi-character jobs."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .multichar_review_ui import MultiCharacterReviewDialog
from .product_mask_ui import ProductMaskEditor
from .multichar import _source_in_job, verify_job


class MultiCharacterPanel(QWidget):
    def __init__(self, model_cache: Path, parent=None):
        super().__init__(parent)
        self.model_cache = model_cache
        self.worker: QProcess | None = None
        self._stdout = ""
        self._last_result: dict | None = None
        self._buttons: list[QPushButton] = []
        layout = QVBoxLayout(self)
        note = QLabel(
            "สร้างคลิปหลายคาแรกเตอร์จากวิดีโอที่บันทึกไว้: เตรียมชุดงาน 1–8 ภาพในเครื่อง "
            "แล้วเรนเดอร์ทีละตัวบนเครื่อง GPU ที่ติดตั้ง Wan-Animate ครบ "
            "ภาพสินค้าและปากต้องตรวจจากผลจริงก่อนนำไปใช้"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        layout.addLayout(form)
        self.source = QLineEdit()
        form.addRow("คลิปต้นฉบับ", self._browse_row(
            self.source, lambda: self._select_file(self.source, "เลือกคลิปต้นฉบับ", "Video (*.mp4 *.mov *.avi *.mkv)")))
        self.characters = QPlainTextEdit()
        self.characters.setPlaceholderText("ภาพคาแรกเตอร์ 1–8 ไฟล์; หนึ่งพาธต่อบรรทัด")
        self.characters.setMaximumHeight(95)
        character_row = QHBoxLayout()
        character_row.addWidget(self.characters)
        choose = QPushButton("เพิ่มภาพ…")
        choose.clicked.connect(self._select_characters)
        self._buttons.append(choose)
        character_row.addWidget(choose)
        form.addRow("ภาพคาแรกเตอร์", character_row)
        self.mode = QComboBox()
        self.mode.addItem("ช่วงบนและแขน", "upper_body")
        self.mode.addItem("ทั้งตัวถึงข้อเท้า", "full_body")
        form.addRow("ขอบเขต", self.mode)
        self.scene_mode = QComboBox()
        self.scene_mode.addItem("ใช้คนและฉากจากภาพอ้างอิง", "animation")
        self.scene_mode.addItem("เปลี่ยนคนและคงฉากต้นฉบับ", "replacement")
        form.addRow("ฉาก", self.scene_mode)
        self.destination = QLineEdit(str(Path.home() / "Videos" / "RoiLook Studio" / "Multi-character jobs"))
        form.addRow("โฟลเดอร์เก็บงาน", self._browse_row(
            self.destination, lambda: self._select_dir(self.destination, "เลือกโฟลเดอร์เก็บงาน")))
        self.job = QLineEdit()
        self.job.setPlaceholderText("จะเติมให้อัตโนมัติหลังเตรียมงาน หรือเลือกชุดงานเดิม")
        form.addRow("ชุดงาน", self._browse_row(
            self.job, lambda: self._select_dir(self.job, "เลือกชุดงานหลายคาแรกเตอร์")))

        actions = QHBoxLayout()
        self.prepare_button = QPushButton("ตรวจและเตรียมงาน")
        self.prepare_button.clicked.connect(self._prepare)
        actions.addWidget(self.prepare_button)
        self._buttons.append(self.prepare_button)
        layout.addLayout(actions)

        gpu_note = QLabel("เรนเดอร์บนเครื่อง GPU: ระบุพาธของ Wan2.2 Animate และน้ำหนักโมเดลในเครื่องนั้น")
        gpu_note.setWordWrap(True)
        layout.addWidget(gpu_note)
        gpu_form = QFormLayout()
        layout.addLayout(gpu_form)
        self.wan_repo = QLineEdit()
        gpu_form.addRow("Wan2.2 repository", self._browse_row(
            self.wan_repo, lambda: self._select_dir(self.wan_repo, "เลือก Wan2.2 repository")))
        self.weights = QLineEdit()
        gpu_form.addRow("น้ำหนัก Animate", self._browse_row(
            self.weights, lambda: self._select_dir(self.weights, "เลือกโฟลเดอร์น้ำหนัก Animate")))
        self.process_models = QLineEdit()
        gpu_form.addRow("โมเดลเตรียมภาพ", self._browse_row(
            self.process_models, lambda: self._select_dir(self.process_models, "เลือกโมเดล preprocessing")))
        self.gpu_python = QLineEdit(sys.executable)
        gpu_form.addRow("Python ของ Wan", self.gpu_python)
        self.retarget = QComboBox()
        self.retarget.addItem("ไม่ปรับสัดส่วน (เริ่มทดลอง)", "none")
        self.retarget.addItem("พื้นฐาน (ท่าเริ่มต้นต้องกางแขนเห็นชัด)", "basic")
        self.retarget.addItem("ขั้นสูง (ต้องมี FLUX.1-Kontext-dev)", "enhanced")
        gpu_form.addRow("ปรับท่าทาง", self.retarget)
        self.retry_character = QSpinBox()
        self.retry_character.setRange(0, 8)
        self.retry_character.setSpecialValueText("ไม่บังคับเรนเดอร์ใหม่")
        gpu_form.addRow("เรนเดอร์ใหม่เฉพาะ", self.retry_character)
        self.product_keyframes = QLineEdit()
        self.product_keyframes.setPlaceholderText("ไม่บังคับ • JSON กรอบสินค้าตามเวลา; ดูคู่มือ")
        self.job.textChanged.connect(lambda _text: self.product_keyframes.clear())
        product_row = self._browse_row(
            self.product_keyframes,
            lambda: self._select_file(self.product_keyframes, "เลือกไฟล์กรอบสินค้า", "JSON (*.json)"))
        draw_button = QPushButton("วาด…")
        draw_button.clicked.connect(self._edit_product_mask)
        product_row.addWidget(draw_button)
        self._buttons.append(draw_button)
        gpu_form.addRow("กรอบสินค้าจริง", product_row)
        render_row = QHBoxLayout()
        self.gpu_check_button = QPushButton("ตรวจ GPU")
        self.gpu_check_button.clicked.connect(self._gpu_check)
        render_row.addWidget(self.gpu_check_button)
        self._buttons.append(self.gpu_check_button)
        self.render_button = QPushButton("เรนเดอร์/ทำต่อ และสร้างตาราง")
        self.render_button.clicked.connect(self._render)
        render_row.addWidget(self.render_button)
        self._buttons.append(self.render_button)
        self.open_button = QPushButton("เปิดผลเปรียบเทียบ")
        self.open_button.clicked.connect(self._open_comparison)
        render_row.addWidget(self.open_button)
        layout.addLayout(render_row)
        review_row = QHBoxLayout()
        self.review_button = QPushButton("ตรวจภาพทีละเฟรม")
        self.review_button.clicked.connect(self._review)
        self._buttons.append(self.review_button)
        review_row.addWidget(self.review_button)
        self.export_button = QPushButton("ส่งออกผลที่อนุมัติ")
        self.export_button.clicked.connect(self._export)
        self._buttons.append(self.export_button)
        review_row.addWidget(self.export_button)
        layout.addLayout(review_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.status = QLabel("ยังไม่ได้เตรียมงาน • ฟีเจอร์นี้ไม่ใช่ภาพสด")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch(1)

    def _browse_row(self, edit: QLineEdit, callback) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(edit)
        button = QPushButton("เลือก…")
        button.clicked.connect(callback)
        row.addWidget(button)
        self._buttons.append(button)
        return row

    def _select_file(self, edit: QLineEdit, title: str, filter_text: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, title, "", filter_text)
        if path:
            edit.setText(path)

    def _select_dir(self, edit: QLineEdit, title: str) -> None:
        path = QFileDialog.getExistingDirectory(self, title)
        if path:
            edit.setText(path)

    def _select_characters(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "เลือกภาพคาแรกเตอร์", "",
                                                "Image (*.png *.jpg *.jpeg *.webp)")
        if paths:
            existing = [line.strip() for line in self.characters.toPlainText().splitlines() if line.strip()]
            self.characters.setPlainText("\n".join(dict.fromkeys([*existing, *paths])))

    def _prepare(self) -> None:
        paths = [line.strip() for line in self.characters.toPlainText().splitlines() if line.strip()]
        if not self.source.text().strip() or not 1 <= len(paths) <= 8 or not self.destination.text().strip():
            self.status.setText("เลือกคลิปต้นฉบับ ภาพคาแรกเตอร์ 1–8 ภาพ และโฟลเดอร์เก็บงาน")
            return
        args = ["prepare", "--source", self.source.text().strip(),
                "--mode", str(self.mode.currentData()),
                "--scene-mode", str(self.scene_mode.currentData()),
                "--model-cache", str(self.model_cache),
                "--destination", self.destination.text().strip()]
        for path in paths:
            args.extend(("--character", path))
        self._start(args)

    def _render(self) -> None:
        fields = [self.job, self.wan_repo, self.weights, self.process_models, self.gpu_python]
        if any(not field.text().strip() for field in fields):
            self.status.setText("เลือกชุดงานและระบุ Wan repository, น้ำหนัก, โมเดลเตรียมภาพ และ Python บนเครื่อง GPU")
            return
        args = ["render", "--job", self.job.text().strip(),
                "--wan-repo", self.wan_repo.text().strip(),
                "--model-dir", self.weights.text().strip(),
                "--preprocess-models", self.process_models.text().strip(),
                "--python", self.gpu_python.text().strip(),
                "--retarget", str(self.retarget.currentData())]
        if self.product_keyframes.text().strip():
            mask = Path(self.product_keyframes.text().strip())
            portable_mask = Path(self.job.text().strip()) / "product-keyframes.json"
            if not mask.is_file() and portable_mask.is_file():
                mask = portable_mask
                self.product_keyframes.setText(str(mask))
            args.extend(("--product-keyframes", str(mask)))
        if self.retry_character.value():
            args.extend(("--retry-character", str(self.retry_character.value())))
        self._start(args)

    def _gpu_check(self) -> None:
        if not self.gpu_python.text().strip():
            self.status.setText("ระบุ Python ของ Wan ก่อนตรวจ GPU")
            return
        self._start(["gpu-check", "--python", self.gpu_python.text().strip()])

    def _start(self, args: list[str]) -> None:
        if self.worker and self.worker.state() != QProcess.ProcessState.NotRunning:
            return
        self._stdout = ""
        self._last_result = None
        self.progress.setValue(0)
        self.status.setText("กำลังทำงานในเครื่อง…")
        for button in self._buttons:
            button.setEnabled(False)
        self.worker = QProcess(self)
        self.worker.readyReadStandardOutput.connect(self._read_stdout)
        self.worker.finished.connect(self._finished)
        self.worker.errorOccurred.connect(self._error)
        if getattr(sys, "frozen", False):
            self.worker.start(sys.executable, ["--multichar-cli", *args])
        else:
            self.worker.start(sys.executable, ["-m", "roilook.multichar_cli", *args])

    def _read_stdout(self) -> None:
        if self.worker is None:
            return
        self._stdout += bytes(self.worker.readAllStandardOutput()).decode("utf-8", errors="replace")
        while "\n" in self._stdout:
            line, self._stdout = self._stdout.split("\n", 1)
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("event") == "progress":
                self.progress.setValue(round(100 * item["done"] / max(1, item["total"])))
                self.status.setText(item["message"])
            elif "status" in item:
                self._last_result = item

    def _finished(self, code: int, _status) -> None:
        self._read_stdout()
        if code == 0 and self._last_result:
            result = self._last_result
            if result["status"] == "prepared":
                self.job.setText(result["job"])
                self.product_keyframes.clear()
                warnings = result.get("warnings", [])
                message = "เตรียมชุดงานแล้ว • ย้ายไปเครื่อง GPU เพื่อเรนเดอร์: " + result["job"]
                if warnings:
                    message += "\nต้องตรวจ: " + "; ".join(warnings)
                self.status.setText(message)
            elif result["status"] == "completed":
                self.status.setText("สร้างวิดีโอเปรียบเทียบแล้ว • ตรวจใบหน้า ปาก มือ และสินค้า: " + result["comparison"])
            elif result["status"] == "exported":
                self.status.setText("ส่งออกผลที่ตรวจแล้ว: " + result["output"])
            elif result["status"] == "gpu_ready":
                devices = result["gpu"]["devices"]
                self.status.setText("GPU พร้อม: " + ", ".join(
                    f"{item['name']} {item['total_memory_gb']} GB" for item in devices))
            self.progress.setValue(100)
        else:
            message = bytes(self.worker.readAllStandardError()).decode("utf-8", errors="replace") if self.worker else ""
            try:
                message = json.loads(message.splitlines()[-1]).get("error", message)
            except (IndexError, json.JSONDecodeError):
                pass
            self.status.setText("งานไม่สำเร็จ: " + (message or f"exit {code}"))
        for button in self._buttons:
            button.setEnabled(True)

    def _error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.status.setText("เริ่มโปรเซสหลายคาแรกเตอร์ไม่ได้")
            for button in self._buttons:
                button.setEnabled(True)

    def _open_comparison(self) -> None:
        path = Path(self.job.text().strip()) / "comparison.mp4"
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.status.setText("ยังไม่มีวิดีโอเปรียบเทียบในชุดงานนี้")

    def _edit_product_mask(self) -> None:
        if not self.job.text().strip():
            self.status.setText("เตรียมชุดงานก่อนวาดขอบสินค้า เพื่อเก็บกรอบไว้ในชุดงาน")
            return
        try:
            root = Path(self.job.text().strip()).resolve(strict=True)
            manifest = verify_job(root)
            source = _source_in_job(root, manifest)
            output = root / "product-keyframes.json"
            editor = ProductMaskEditor(source, output, self)
            if editor.exec():
                self.product_keyframes.setText(str(output.resolve()))
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            self.status.setText("เปิดตัววาดขอบสินค้าไม่ได้: " + str(exc))

    def _review(self) -> None:
        if not self.job.text().strip():
            self.status.setText("เลือกชุดงานก่อนตรวจผล")
            return
        try:
            dialog = MultiCharacterReviewDialog(Path(self.job.text().strip()), self)
            dialog.exec()
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            self.status.setText("เปิดหน้าตรวจผลไม่ได้: " + str(exc))

    def _export(self) -> None:
        if not self.job.text().strip():
            self.status.setText("เลือกชุดงานก่อนส่งออก")
            return
        path, _ = QFileDialog.getSaveFileName(self, "ส่งออกคลิปที่อนุมัติแล้ว", "",
                                              "Video (*.mp4)")
        if path:
            self._start(["export", "--job", self.job.text().strip(),
                         "--output", path])

    def shutdown(self) -> None:
        if self.worker and self.worker.state() != QProcess.ProcessState.NotRunning:
            self.worker.terminate()
            if not self.worker.waitForFinished(3000):
                self.worker.kill()
                self.worker.waitForFinished(2000)
