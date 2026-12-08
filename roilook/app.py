"""Thai Windows desktop UI for the verified batch workflow."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import uuid

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

from .batch import create_manifest
from .library import CharacterLibrary, app_data_dir
from .obs_ui import ObsPanel
from .channel_ui import ChannelPanel
from .commerce_ui import CommercePanel
from .diagnostics_ui import DiagnosticsPanel
from .fullbody_ui import FullBodyPanel
from .multichar_ui import MultiCharacterPanel
from .preflight import PreflightWizard
from .video_compare import VideoCompareDialog


PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def _child_command(role: str, args: list[str]) -> tuple[str, list[str]]:
    if getattr(sys, "frozen", False):
        return sys.executable, [f"--{role}-worker", *args]
    module = {"batch": "worker", "preview": "preview", "live": "live_worker"}[role]
    return sys.executable, ["-m", f"roilook.{module}", *args]


def _button(label: str, slot) -> QPushButton:
    button = QPushButton(label)
    button.clicked.connect(slot)
    return button


class OutputWindow(QWidget):
    """A clean video-only window for OBS Window Capture."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("RoiLook Output")
        self.resize(650, 750)
        self.setStyleSheet("background: #101e38;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.image = QLabel("พักภาพ")
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setStyleSheet("color: white; font-size: 38px;")
        layout.addWidget(self.image)

    def show_frame(self, pixmap: QPixmap) -> None:
        self.image.setPixmap(pixmap.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def show_slate(self, message: str = "พักภาพ") -> None:
        self.image.clear()
        self.image.setText(message)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.library = CharacterLibrary()
        self.library.seed_demo_once(PROJECT_ROOT / "assets" / "demo")
        self.model_cache = app_data_dir() / "models"
        self.run_dir = app_data_dir() / "runs"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path: Path | None = None
        self.control_path: Path | None = None
        self.batch_process: QProcess | None = None
        self.preview_process: QProcess | None = None
        self.live_process: QProcess | None = None
        self.live_dir: Path | None = None
        self.live_control: Path | None = None
        self.current_product: dict | None = None
        self.output_window = OutputWindow()
        self.live_timer = QTimer(self)
        self.live_timer.setInterval(100)
        self.live_timer.timeout.connect(self._poll_live)
        self._stdout_buffer = ""
        self._build_ui()
        self._refresh_library()
        self._restore_last_run()

    def _build_ui(self) -> None:
        self.setWindowTitle("ร้อยลุค Studio 0.4.1 — RoiLook Studio")
        self.resize(1100, 760)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 18, 20, 18)
        title = QLabel("ร้อยลุค Studio")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(QLabel("ถ่ายครั้งเดียว สร้างหลายคาแรกเตอร์ ไลฟ์ได้หลายช่องทาง"))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.tabs.addTab(self._dashboard_tab(), "ภาพรวม")
        self.tabs.addTab(self._characters_tab(), "คาแรกเตอร์")
        self.tabs.addTab(self._batch_tab(), "โรงงานคลิป")
        self.fullbody_panel = FullBodyPanel(self.model_cache, self)
        self.tabs.addTab(self.fullbody_panel, "เตรียมทั้งตัว")
        self.multichar_panel = MultiCharacterPanel(self.model_cache, self)
        self.multichar_scroll = QScrollArea()
        self.multichar_scroll.setWidgetResizable(True)
        self.multichar_scroll.setWidget(self.multichar_panel)
        self.tabs.addTab(self.multichar_scroll, "หลายคาแรกเตอร์")
        self.tabs.addTab(self._live_tab(), "ภาพสด")
        self.obs_panel = ObsPanel(lambda: self.live_dir, lambda: self.live_format.currentData())
        self.tabs.addTab(self.obs_panel, "OBS/เสียง")
        self.channel_panel = ChannelPanel(self.obs_panel)
        self.tabs.addTab(self.channel_panel, "ปลายทาง")
        self.commerce_panel = CommercePanel(self)
        self.tabs.addTab(self.commerce_panel, "เครื่องมือขาย")
        self.diagnostics_panel = DiagnosticsPanel(self, PROJECT_ROOT / "assets/demo/source-with-audio.mp4", PROJECT_ROOT / "assets/demo/portrait-2.png")
        self.tabs.addTab(self.diagnostics_panel, "วินิจฉัย")
        for index, label in {1: "คลังคาแรกเตอร์", 5: "ภาพสดทดลอง", 6: "OBS และเสียง", 7: "ปลายทางทดสอบ"}.items():
            self.tabs.setTabToolTip(index, label)
        self.setCentralWidget(root)
        self.setStyleSheet("""
            QWidget { font-family: 'Leelawadee UI'; font-size: 14px; color: #172033; }
            QMainWindow, QTabWidget::pane { background: #f6f8fc; }
            QLabel#title { font-size: 28px; font-weight: 700; color: #132b5c; }
            QPushButton { background: #2254b8; color: white; border: 0; border-radius: 6px; padding: 9px 14px; }
            QPushButton:disabled { background: #aeb9cb; }
            QPushButton:hover:enabled { background: #174491; }
            QLineEdit, QListWidget, QTableWidget { background: white; border: 1px solid #cbd4e3; border-radius: 5px; padding: 5px; }
            QTabBar::tab { padding: 10px 9px; }
            QTabBar::tab:selected { background: #e6eeff; color: #123d8e; }
        """)

    def _dashboard_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setSpacing(14)
        self.library_count = QLabel()
        box.addWidget(self.library_count)
        box.addWidget(QLabel(f"ข้อมูลแอป: {app_data_dir()}"))
        box.addWidget(QLabel(f"เครื่องประมวลผล: CPU • {os.cpu_count() or '?'} logical processors"))
        box.addWidget(QLabel("เครื่องมือที่ใช้งานได้: แปลงใบหน้าในคลิปด้วย MediaPipe + OpenCV และคิวงานแยกโปรเซส"))
        box.addWidget(QLabel("ภาพสด: รุ่นทดลองผ่านกล้องหรือไฟล์ พร้อมหน้าต่าง output สะอาดสำหรับ OBS"))
        box.addWidget(QLabel("เชื่อม OBS และบันทึกทดสอบผ่าน obs-websocket ได้; ปลายทางหลายแห่งรองรับเฉพาะการทดสอบในเครื่อง"))
        box.addWidget(QLabel("ภาพตัวอย่างเป็นบุคคลสังเคราะห์; การแปลงนี้เปลี่ยนเฉพาะบริเวณใบหน้า"))
        box.addWidget(_button("เริ่มตรวจความพร้อม", self._open_preflight))
        box.addWidget(_button("เริ่มที่คลังคาแรกเตอร์", lambda: self.tabs.setCurrentIndex(1)))
        box.addStretch()
        return page

    def _characters_tab(self) -> QWidget:
        page = QWidget()
        box = QHBoxLayout(page)
        left = QVBoxLayout()
        left.addWidget(QLabel("คาแรกเตอร์ที่บันทึกไว้"))
        self.character_search = QLineEdit()
        self.character_search.setPlaceholderText("ค้นหาชื่อหรือกลุ่ม")
        self.character_search.textChanged.connect(self._filter_characters)
        left.addWidget(self.character_search)
        self.character_list = QListWidget()
        self.character_list.currentItemChanged.connect(self._show_character)
        left.addWidget(self.character_list)
        controls = QHBoxLayout()
        controls.addWidget(_button("เพิ่มภาพ", self._import_character))
        controls.addWidget(_button("เพิ่มตัวอย่างสังเคราะห์", self._import_demo))
        controls.addWidget(_button("ลบที่เลือก", self._delete_character))
        left.addLayout(controls)
        edit_controls = QHBoxLayout()
        edit_controls.addWidget(_button("แก้ชื่อ", self._rename_character))
        edit_controls.addWidget(_button("จัดกลุ่ม", self._group_character))
        left.addLayout(edit_controls)
        box.addLayout(left, 2)
        right = QVBoxLayout()
        self.character_preview = QLabel("เลือกคาแรกเตอร์เพื่อดูภาพ")
        self.character_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.character_preview.setMinimumSize(340, 340)
        right.addWidget(self.character_preview)
        self.character_detail = QLabel("ภาพที่นำเข้าจะคัดลอกไปยังข้อมูลแอป")
        self.character_detail.setWordWrap(True)
        right.addWidget(self.character_detail)
        right.addStretch()
        box.addLayout(right, 1)
        return page

    def _batch_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        form = QFormLayout()
        self.input_edit = QLineEdit()
        self.input_edit.textChanged.connect(self._invalidate_preview)
        self.output_edit = QLineEdit(str(Path.home() / "Videos" / "RoiLook Studio"))
        for label, edit, slot in (
            ("คลิปต้นฉบับ", self.input_edit, self._choose_input),
            ("โฟลเดอร์ผลลัพธ์", self.output_edit, self._choose_output),
        ):
            row = QHBoxLayout()
            row.addWidget(edit)
            row.addWidget(_button("เลือก…", slot))
            form.addRow(label, row)
        box.addLayout(form)
        box.addWidget(QLabel("เลือกคาแรกเตอร์ที่จะสร้างคลิป (สูงสุด 100 แบบ)"))
        self.batch_characters = QListWidget()
        self.batch_characters.itemChanged.connect(self._invalidate_preview)
        self.batch_characters.setMaximumHeight(170)
        box.addWidget(self.batch_characters)
        self.batch_estimate = QLabel("จำนวนผลลัพธ์: 0")
        box.addWidget(self.batch_estimate)
        action_row = QHBoxLayout()
        action_row.addWidget(_button("ดูภาพก่อน/หลัง", self._start_preview))
        self.start_button = _button("เริ่มสร้างคลิป", self._start_batch)
        action_row.addWidget(self.start_button)
        self.pause_button = _button("พักงาน", lambda: self._write_control("pause"))
        action_row.addWidget(self.pause_button)
        self.resume_button = _button("ทำต่อ", self._resume_batch)
        action_row.addWidget(self.resume_button)
        self.cancel_button = _button("ยกเลิกงาน", lambda: self._write_control("cancel"))
        action_row.addWidget(self.cancel_button)
        box.addLayout(action_row)
        self.preview_image = QLabel("ภาพพรีวิวจะปรากฏตรงนี้")
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.setMinimumHeight(170)
        box.addWidget(self.preview_image)
        self.preview_accepted = QCheckBox("ตรวจภาพพรีวิวแล้ว ยอมรับผลตัวอย่างนี้")
        self.preview_accepted.setEnabled(False)
        self.preview_accepted.toggled.connect(lambda _checked: self._set_running(bool(self.batch_process and self.batch_process.state() != QProcess.ProcessState.NotRunning)))
        box.addWidget(self.preview_accepted)
        self.progress = QProgressBar()
        box.addWidget(self.progress)
        self.batch_status = QLabel("เลือกคลิปและคาแรกเตอร์เพื่อเริ่ม")
        box.addWidget(self.batch_status)
        self.jobs_table = QTableWidget(0, 4)
        self.jobs_table.setHorizontalHeaderLabels(["คาแรกเตอร์", "สถานะ", "ความคืบหน้า", "ไฟล์ผลลัพธ์"])
        self.jobs_table.horizontalHeader().setStretchLastSection(True)
        box.addWidget(self.jobs_table)
        box.addWidget(_button("ดูผลลัพธ์ MP4 ก่อน/หลังจากงานที่เลือก", self._open_compare_result))
        box.addWidget(QLabel("เครื่องมือนี้เปลี่ยนเฉพาะใบหน้า บทพูด ท่าทาง ผม และเสื้อยังเป็นของคลิปต้นฉบับ"))
        self._set_running(False)
        return page

    def _live_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setSpacing(12)
        box.addWidget(QLabel("ภาพสดรุ่นทดลอง: ใช้กล้องหมายเลข 0 หรือเลือกคลิปเพื่อทดสอบโดยไม่ใช้กล้อง"))
        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("แหล่งภาพ"))
        self.live_source = QLineEdit("0")
        source_row.addWidget(self.live_source)
        source_row.addWidget(_button("เลือกคลิปทดสอบ…", self._choose_live_file))
        box.addLayout(source_row)
        character_row = QHBoxLayout()
        character_row.addWidget(QLabel("คาแรกเตอร์"))
        self.live_character = QComboBox()
        character_row.addWidget(self.live_character)
        box.addLayout(character_row)
        format_row = QHBoxLayout()
        format_row.addWidget(QLabel("รูปแบบภาพ output"))
        self.live_format = QComboBox()
        self.live_format.addItem("แนวตั้ง 9:16", "vertical")
        self.live_format.addItem("แนวนอน 16:9", "horizontal")
        format_row.addWidget(self.live_format)
        format_row.addWidget(QLabel("กรอบสีเขียวในพรีวิวคือพื้นที่ปลอดภัยสำหรับข้อความ"))
        box.addLayout(format_row)
        actions = QHBoxLayout()
        actions.addWidget(_button("ตรวจความพร้อม", self._open_preflight))
        self.live_start = _button("เริ่มภาพสด", self._start_live)
        actions.addWidget(self.live_start)
        self.live_switch = _button("สลับคาแรกเตอร์", self._switch_live)
        actions.addWidget(self.live_switch)
        self.live_pause = _button("ภาพฉุกเฉิน", self._pause_live)
        actions.addWidget(self.live_pause)
        self.live_continue = _button("กลับสู่ภาพ AI", self._continue_live)
        actions.addWidget(self.live_continue)
        self.live_stop = _button("หยุดภาพสด", self._stop_live)
        actions.addWidget(self.live_stop)
        box.addLayout(actions)
        self.live_status = QLabel("ยังไม่เริ่ม")
        box.addWidget(self.live_status)
        previews = QHBoxLayout()
        self.original_preview = QLabel("ภาพต้นฉบับ")
        self.processed_preview = QLabel("ภาพ AI")
        for widget in (self.original_preview, self.processed_preview):
            widget.setMinimumSize(300, 290)
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            widget.setStyleSheet("background: #e8edf6; border-radius: 6px;")
            previews.addWidget(widget)
        box.addLayout(previews)
        box.addWidget(QLabel("แท็บ OBS และเสียงเชื่อมไฟล์ภาพ AI เข้า OBS โดยตรงและเลือกไมค์ที่ OBS รับเพียงทางเดียว"))
        box.addWidget(QLabel("การทดสอบด้วยคลิปส่งเฉพาะภาพ ไม่มีเสียงคลิปเข้า OBS โดยอัตโนมัติ"))
        box.addStretch()
        self._set_live_running(False)
        return page

    def _refresh_library(self) -> None:
        characters = self.library.list()
        self.character_list.clear()
        self.batch_characters.clear()
        for item in characters:
            pixmap = QPixmap(item["path"]).scaled(52, 52, Qt.AspectRatioMode.KeepAspectRatio)
            entry = QListWidgetItem(QIcon(pixmap), item["name"])
            entry.setData(Qt.ItemDataRole.UserRole, item)
            self.character_list.addItem(entry)
            batch_entry = QListWidgetItem(QIcon(pixmap), item["name"])
            batch_entry.setData(Qt.ItemDataRole.UserRole, item)
            batch_entry.setFlags(batch_entry.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            batch_entry.setCheckState(Qt.CheckState.Unchecked)
            self.batch_characters.addItem(batch_entry)
        self.library_count.setText(f"คลังคาแรกเตอร์: {len(characters)} แบบ")
        self.live_character.clear()
        for item in characters:
            self.live_character.addItem(item["name"], item["path"])
        self._filter_characters()

    def _filter_characters(self, *_args) -> None:
        query = self.character_search.text().strip().casefold()
        for index in range(self.character_list.count()):
            row = self.character_list.item(index)
            item = row.data(Qt.ItemDataRole.UserRole)
            row.setHidden(query not in f"{item['name']} {item.get('group', '')}".casefold())

    def _show_character(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is None:
            self.character_preview.clear()
            return
        item = current.data(Qt.ItemDataRole.UserRole)
        self.character_preview.setPixmap(QPixmap(item["path"]).scaled(340, 340, Qt.AspectRatioMode.KeepAspectRatio))
        self.character_detail.setText(f"{item['name']} • กลุ่ม {item.get('group') or 'ไม่ระบุ'} • เวอร์ชัน {item['version']} • ยืนยันสิทธิ์ใช้ภาพแล้ว")

    def _rename_character(self) -> None:
        current = self.character_list.currentItem()
        if current is None:
            return
        item = current.data(Qt.ItemDataRole.UserRole)
        name, ok = QInputDialog.getText(self, "แก้ชื่อคาแรกเตอร์", "ชื่อใหม่", text=item["name"])
        if ok:
            try:
                self.library.update(item["id"], name=name)
                self._refresh_library()
            except ValueError as exc:
                QMessageBox.warning(self, "แก้ไขไม่ได้", str(exc))

    def _group_character(self) -> None:
        current = self.character_list.currentItem()
        if current is None:
            return
        item = current.data(Qt.ItemDataRole.UserRole)
        group, ok = QInputDialog.getText(self, "จัดกลุ่มคาแรกเตอร์", "ชื่อกลุ่ม", text=item.get("group", ""))
        if ok:
            self.library.update(item["id"], group=group)
            self._refresh_library()

    def _import_character(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "เลือกภาพคาแรกเตอร์", "", "รูปภาพ (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        name, ok = QInputDialog.getText(self, "ชื่อคาแรกเตอร์", "ตั้งชื่อคาแรกเตอร์", text=Path(path).stem)
        if not ok:
            return
        response = QMessageBox.question(self, "สิทธิ์การใช้ภาพ", "คุณมีสิทธิ์ใช้ภาพนี้สำหรับแปลงวิดีโอหรือไม่?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if response != QMessageBox.StandardButton.Yes:
            return
        try:
            self.library.add(Path(path), name, authorized=True)
            self._refresh_library()
        except Exception as exc:
            QMessageBox.warning(self, "เพิ่มคาแรกเตอร์ไม่สำเร็จ", str(exc))

    def _import_demo(self) -> None:
        existing = {item["name"] for item in self.library.list()}
        count = 0
        for i in range(2, 13):
            name = f"ตัวอย่างสังเคราะห์ {i - 1:02d}"
            if name in existing:
                continue
            self.library.add(PROJECT_ROOT / "assets" / "demo" / f"portrait-{i}.png", name, authorized=True)
            count += 1
        self._refresh_library()
        QMessageBox.information(self, "เพิ่มตัวอย่างแล้ว", f"เพิ่มคาแรกเตอร์สังเคราะห์ {count} แบบ")

    def _delete_character(self) -> None:
        current = self.character_list.currentItem()
        if current is None:
            return
        item = current.data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(self, "ลบคาแรกเตอร์", f"ลบ {item['name']} หรือไม่?") == QMessageBox.StandardButton.Yes:
            self.library.remove(item["id"])
            self._refresh_library()

    def _choose_input(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "เลือกคลิปต้นฉบับ", "", "วิดีโอ (*.mp4 *.mov *.mkv *.webm)")
        if path:
            self.input_edit.setText(path)

    def _choose_output(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "เลือกโฟลเดอร์ผลลัพธ์", self.output_edit.text())
        if path:
            self.output_edit.setText(path)

    def _choose_live_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "เลือกคลิปทดสอบภาพสด", "", "วิดีโอ (*.mp4 *.mov *.mkv *.webm)")
        if path:
            self.live_source.setText(path)

    def _selected_characters(self) -> list[dict]:
        return [self.batch_characters.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.batch_characters.count()) if self.batch_characters.item(i).checkState() == Qt.CheckState.Checked]

    def _invalidate_preview(self, *_args) -> None:
        if not hasattr(self, "preview_accepted"):
            return
        self.preview_accepted.setChecked(False)
        self.preview_accepted.setEnabled(False)
        count = len(self._selected_characters())
        try:
            size_mb = Path(self.input_edit.text()).stat().st_size * count / (1024 * 1024)
            self.batch_estimate.setText(f"จำนวนผลลัพธ์: {count} • ขนาดผลรวมคร่าว ๆ {size_mb:.1f} MB (ขึ้นกับการเข้ารหัส)")
        except OSError:
            self.batch_estimate.setText(f"จำนวนผลลัพธ์: {count}")
        self._set_running(bool(self.batch_process and self.batch_process.state() != QProcess.ProcessState.NotRunning))

    def _start_preview(self) -> None:
        selected = self._selected_characters()
        if not Path(self.input_edit.text()).is_file() or not selected:
            QMessageBox.warning(self, "ข้อมูลไม่ครบ", "เลือกคลิปต้นฉบับและคาแรกเตอร์อย่างน้อยหนึ่งแบบ")
            return
        if self.preview_process and self.preview_process.state() != QProcess.ProcessState.NotRunning:
            return
        target = app_data_dir() / "preview.png"
        self.preview_image.setText("กำลังสร้างภาพพรีวิว…")
        process = QProcess(self)
        process.setWorkingDirectory(str(PROJECT_ROOT))
        process.finished.connect(lambda code, _status: self._preview_finished(code, target, process))
        executable, args = _child_command("preview", ["--input", self.input_edit.text(), "--character", selected[0]["path"], "--output", str(target), "--model-cache", str(self.model_cache)])
        process.start(executable, args)
        self.preview_process = process

    def _preview_finished(self, code: int, target: Path, process: QProcess) -> None:
        if code != 0 or not target.exists():
            error = bytes(process.readAllStandardError()).decode("utf-8", "replace")
            self.preview_image.setText("สร้างภาพพรีวิวไม่สำเร็จ")
            QMessageBox.warning(self, "พรีวิวไม่สำเร็จ", error[-500:] or "ตรวจภาพต้นฉบับและคาแรกเตอร์")
            return
        pixmap = QPixmap(str(target)).scaled(900, 250, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.preview_image.setPixmap(pixmap)
        self.preview_accepted.setEnabled(True)

    def _start_batch(self) -> None:
        if self.batch_process and self.batch_process.state() != QProcess.ProcessState.NotRunning:
            return
        if not self.preview_accepted.isChecked():
            QMessageBox.warning(self, "ตรวจภาพก่อน", "สร้างภาพพรีวิวและยืนยันผลตัวอย่างก่อนเริ่มงานชุดใหญ่")
            return
        selected = self._selected_characters()
        try:
            self.manifest_path = self.run_dir / f"run-{uuid.uuid4().hex}.json"
            create_manifest(
                Path(self.input_edit.text()),
                [Path(item["path"]) for item in selected],
                Path(self.output_edit.text()),
                self.manifest_path,
                details=selected,
                snapshot=True,
            )
            (app_data_dir() / "last-run.txt").write_text(str(self.manifest_path), encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "เริ่มงานไม่ได้", str(exc))
            return
        self.control_path = self.manifest_path.with_suffix(".control")
        self._write_control("run")
        self._populate_jobs()
        self._launch_worker()

    def _restore_last_run(self) -> None:
        try:
            path = Path((app_data_dir() / "last-run.txt").read_text(encoding="utf-8").strip())
            if path.parent.resolve() != self.run_dir.resolve() or not path.is_file():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
            self.manifest_path = path
            self.control_path = path.with_suffix(".control")
            self.input_edit.setText(data["input"])
            if data.get("jobs"):
                self.output_edit.setText(str(Path(data["jobs"][0]["output"]).parent))
            self._populate_jobs()
            completed = sum(job["status"] == "completed" for job in data["jobs"])
            remaining = sum(job["status"] in {"pending", "running", "paused", "failed"} for job in data["jobs"])
            self.batch_status.setText(f"งานล่าสุด: เสร็จ {completed} • รอทำต่อ {remaining}")
            self._set_running(False)
        except (OSError, ValueError, KeyError, TypeError):
            return

    def _resume_batch(self) -> None:
        if self.batch_process and self.batch_process.state() != QProcess.ProcessState.NotRunning:
            self._write_control("run")
            self.batch_status.setText("กำลังทำงานต่อ")
        elif self.manifest_path and self.manifest_path.exists():
            self._write_control("run")
            self._launch_worker()

    def _launch_worker(self) -> None:
        if self.manifest_path is None or self.control_path is None:
            return
        self._stdout_buffer = ""
        process = QProcess(self)
        process.setWorkingDirectory(str(PROJECT_ROOT))
        process.readyReadStandardOutput.connect(self._read_worker)
        process.finished.connect(self._worker_finished)
        executable, args = _child_command("batch", ["--resume", "--manifest", str(self.manifest_path), "--model-cache", str(self.model_cache), "--control", str(self.control_path)])
        process.start(executable, args)
        self.batch_process = process
        self.batch_status.setText("กำลังสร้างคลิป…")
        self._set_running(True)

    def _write_control(self, action: str) -> None:
        if self.control_path:
            self.control_path.write_text(action, encoding="utf-8")
        if action == "pause":
            self.batch_status.setText("กำลังพักงาน…")
        elif action == "cancel":
            self.batch_status.setText("กำลังยกเลิกงาน…")

    def _read_worker(self) -> None:
        if not self.batch_process:
            return
        self._stdout_buffer += bytes(self.batch_process.readAllStandardOutput()).decode("utf-8", "replace")
        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "progress":
                self.progress.setValue(event["percent"])
            self._populate_jobs()

    def _populate_jobs(self) -> None:
        if not self.manifest_path or not self.manifest_path.exists():
            return
        try:
            jobs = json.loads(self.manifest_path.read_text(encoding="utf-8"))["jobs"]
        except (OSError, ValueError, KeyError):
            return
        self.jobs_table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            for column, value in enumerate((job.get("character_name", Path(job["character"]).stem), job["status"], f"{job['progress']}%", Path(job["output"]).name)):
                self.jobs_table.setItem(row, column, QTableWidgetItem(value))

    def _open_compare_result(self) -> None:
        row = self.jobs_table.currentRow()
        if row < 0 or not self.manifest_path or not self.manifest_path.is_file():
            QMessageBox.information(self, "เลือกผลลัพธ์", "เลือกงานที่เสร็จแล้วในตารางก่อน")
            return
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            job = data["jobs"][row]
            if job["status"] != "completed":
                raise ValueError("งานนี้ยังไม่เสร็จ")
            dialog = VideoCompareDialog(Path(data["input"]), Path(job["output"]), self)
            dialog.exec()
        except (OSError, ValueError, KeyError, IndexError) as exc:
            QMessageBox.warning(self, "เปิดผลลัพธ์ไม่ได้", str(exc))

    def _worker_finished(self, code: int, _status) -> None:
        self._set_running(False)
        self._populate_jobs()
        if self.manifest_path and self.manifest_path.exists():
            jobs = json.loads(self.manifest_path.read_text(encoding="utf-8"))["jobs"]
            completed = sum(job["status"] == "completed" for job in jobs)
            failed = sum(job["status"] == "failed" for job in jobs)
            pending = sum(job["status"] == "pending" for job in jobs)
            self.batch_status.setText(f"เสร็จ {completed} • ล้มเหลว {failed} • ค้าง {pending}")
        elif code != 0:
            self.batch_status.setText("Worker เริ่มงานไม่สำเร็จ")

    def _set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running and self.preview_accepted.isChecked())
        self.pause_button.setEnabled(running)
        self.cancel_button.setEnabled(running)
        self.resume_button.setEnabled(bool(self.manifest_path))

    def _set_live_running(self, running: bool) -> None:
        self.live_start.setEnabled(not running)
        for button in (self.live_switch, self.live_pause, self.live_continue, self.live_stop):
            button.setEnabled(running)

    def _open_preflight(self) -> None:
        wizard = PreflightWizard(self)
        wizard.exec()

    def _live_command(self, action: str | None, character: str | None = None) -> None:
        if not self.live_control:
            return
        if action is None:
            try:
                action = json.loads(self.live_control.read_text(encoding="utf-8")).get("action", "run")
            except (OSError, ValueError):
                action = "run"
        data = {"action": action}
        if character:
            data["character"] = character
        if self.current_product:
            data["product"] = self.current_product
        temp = self.live_control.with_suffix(".tmp")
        temp.write_text(json.dumps(data), encoding="utf-8")
        temp.replace(self.live_control)

    def _start_live(self) -> None:
        character = self.live_character.currentData()
        source = self.live_source.text().strip()
        if not character or not source:
            QMessageBox.warning(self, "ข้อมูลไม่ครบ", "เลือกแหล่งภาพและคาแรกเตอร์")
            return
        if not source.isdecimal() and not Path(source).is_file():
            QMessageBox.warning(self, "ไม่พบคลิป", "ระบุหมายเลขกล้องหรือคลิปที่มีอยู่")
            return
        self.live_dir = app_data_dir() / "live" / uuid.uuid4().hex
        self.live_dir.mkdir(parents=True, exist_ok=True)
        self.live_control = self.live_dir / "control.json"
        self._live_command("run", character)
        process = QProcess(self)
        process.setWorkingDirectory(str(PROJECT_ROOT))
        process.finished.connect(self._live_finished)
        executable, args = _child_command("live", ["--source", source, "--character", character, "--output-dir", str(self.live_dir), "--model-cache", str(self.model_cache), "--control", str(self.live_control)])
        process.start(executable, args)
        self.live_process = process
        self.output_window.show_slate()
        self.output_window.show()
        self.live_timer.start()
        self.live_status.setText("กำลังเริ่ม AI…")
        self._set_live_running(True)

    def _switch_live(self) -> None:
        character = self.live_character.currentData()
        if character:
            self._live_command("run", character)
            self.live_status.setText("กำลังสลับคาแรกเตอร์…")

    def _pause_live(self) -> None:
        self._live_command("pause", self.live_character.currentData())
        self.output_window.show_slate("พักภาพ")
        self.processed_preview.clear()
        self.processed_preview.setText("พักภาพ")
        self.live_status.setText("พักภาพฉุกเฉิน")

    def _continue_live(self) -> None:
        self._live_command("run", self.live_character.currentData())

    def _stop_live(self) -> None:
        if self.live_process and self.live_process.state() != QProcess.ProcessState.NotRunning:
            self._live_command("stop")
            if not self.live_process.waitForFinished(3000):
                self.live_process.kill()
                self.live_process.waitForFinished(1000)
        self.live_timer.stop()
        self.output_window.show_slate()
        self.output_window.hide()
        self.original_preview.clear()
        self.original_preview.setText("ภาพต้นฉบับ")
        self.processed_preview.clear()
        self.processed_preview.setText("ภาพ AI")
        self._set_live_running(False)
        self.live_status.setText("หยุดภาพสดแล้ว")

    def _poll_live(self) -> None:
        if not self.live_dir:
            return
        status_path = self.live_dir / "status.json"
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        import time
        if time.time() - float(status.get("updated_at", 0)) > 2:
            self.output_window.show_slate("ภาพขาด")
            self.live_status.setText("ภาพขาดหรือ AI หยุดทำงาน")
            return
        # Keep the source preview visible for diagnosis even when the AI output
        # must be replaced with a safe slate (for example, no detectable face).
        original = QPixmap()
        try:
            original.loadFromData((self.live_dir / "original.jpg").read_bytes())
        except OSError:
            pass
        if not original.isNull():
            self.original_preview.setPixmap(original.scaled(self.original_preview.size(), Qt.AspectRatioMode.KeepAspectRatio))
        if status.get("state") != "ready":
            messages = {"paused": "พักภาพ", "stale": "ภาพขาด", "face_missing": "ไม่พบใบหน้า", "engine_error": "AI ขัดข้อง"}
            message = messages.get(status.get("state"), "ภาพขาด")
            self.output_window.show_slate(message)
            self.processed_preview.clear()
            self.processed_preview.setText(message)
            self.live_status.setText(f"{message} • {status.get('fps')} FPS • หน่วง {status.get('latency_ms')} ms")
            return
        mode = self.live_format.currentData() or "vertical"
        output_path = self.live_dir / ("output-vertical.jpg" if mode == "vertical" else "output-horizontal.jpg")
        output = QPixmap()
        try:
            output.loadFromData(output_path.read_bytes())
        except OSError:
            self.output_window.show_slate("ภาพขาด")
            return
        if not output.isNull():
            guided = output.scaled(self.processed_preview.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter = QPainter(guided)
            painter.setPen(QPen(QColor(45, 210, 95), 2))
            painter.drawRect(round(guided.width() * .08), round(guided.height() * .12), round(guided.width() * .84), round(guided.height() * .76))
            painter.end()
            self.processed_preview.setPixmap(guided)
            self.output_window.show_frame(output)
        else:
            self.output_window.show_slate("ภาพขาด")
        self.live_status.setText(f"{status.get('state')} • {status.get('fps')} FPS • หน่วง {status.get('latency_ms')} ms")

    def _live_finished(self, code: int, _status) -> None:
        self.live_timer.stop()
        self.output_window.show_slate("ภาพหยุด")
        self.original_preview.clear()
        self.original_preview.setText("ภาพต้นฉบับ")
        self.processed_preview.clear()
        self.processed_preview.setText("ภาพ AI")
        if self.live_dir:
            # OBS reads these files directly, so replace the last transformed frame
            # even when the worker exits before its own cleanup (camera/model crash).
            from .live_worker import _write_slates
            _write_slates(self.live_dir, "ภาพหยุด")
        self._set_live_running(False)
        if code != 0:
            error = bytes(self.live_process.readAllStandardError()).decode("utf-8", "replace") if self.live_process else ""
            self.live_status.setText("AI สดเริ่มหรือทำงานไม่สำเร็จ")
            if error:
                QMessageBox.warning(self, "AI สดขัดข้อง", error[-600:])
        else:
            self.live_status.setText("หยุดภาพสดแล้ว")

    def closeEvent(self, event) -> None:
        self.channel_panel.shutdown()
        self.obs_panel.shutdown()
        self.diagnostics_panel.shutdown()
        self.fullbody_panel.shutdown()
        self.multichar_panel.shutdown()
        self._stop_live()
        if self.batch_process and self.batch_process.state() != QProcess.ProcessState.NotRunning:
            self._write_control("stop")
            if not self.batch_process.waitForFinished(5000):
                self.batch_process.kill()
                self.batch_process.waitForFinished(2000)
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "LeelawUI.ttf"
    if font_path.exists():
        QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont("Leelawadee UI", 10))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
