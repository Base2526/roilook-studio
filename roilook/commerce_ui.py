"""Product catalog and a local teleprompter for the seller."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from .commerce import ProductCatalog
from .library import app_data_dir


class CommercePanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.catalog = ProductCatalog()
        box = QVBoxLayout(self)
        box.addWidget(QLabel("ป้ายสินค้าแสดงบนภาพ AI แนวตั้งและแนวนอนภายในพื้นที่ปลอดภัย; teleprompter อ่านได้เฉพาะในแอป"))
        self.items = QListWidget()
        box.addWidget(self.items)
        form = QFormLayout()
        self.name = QLineEdit()
        self.price = QLineEdit()
        self.call_to_action = QLineEdit()
        form.addRow("สินค้า", self.name)
        form.addRow("ราคา", self.price)
        form.addRow("คำชวนซื้อ", self.call_to_action)
        box.addLayout(form)
        actions = QHBoxLayout()
        for label, handler in (("บันทึกสินค้า", self.add_product), ("ลบที่เลือก", self.delete_product), ("ขึ้นป้ายบนภาพ AI", self.apply_product), ("เอาป้ายออก", self.clear_product)):
            button = QPushButton(label)
            button.clicked.connect(handler)
            actions.addWidget(button)
        box.addLayout(actions)
        self.status = QLabel("เลือกสินค้าแล้วกดขึ้นป้าย")
        box.addWidget(self.status)
        box.addWidget(QLabel("สคริปต์สำหรับผู้ขาย (ไม่ส่งออก OBS)"))
        self.teleprompter = QTextEdit()
        self.teleprompter.setPlaceholderText("พิมพ์บทพูดไว้ที่นี่")
        self.script_path = app_data_dir() / "teleprompter.txt"
        try:
            self.teleprompter.setPlainText(self.script_path.read_text(encoding="utf-8"))
        except OSError:
            pass
        self.teleprompter.textChanged.connect(self.save_script)
        box.addWidget(self.teleprompter)
        self._refresh()

    def save_script(self) -> None:
        self.script_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.script_path.with_suffix(".tmp")
        temporary.write_text(self.teleprompter.toPlainText(), encoding="utf-8")
        temporary.replace(self.script_path)

    def _refresh(self) -> None:
        self.items.clear()
        for product in self.catalog.list():
            item = QListWidgetItem(f"{product['name']} • {product['price']}")
            item.setData(256, product)
            self.items.addItem(item)

    def add_product(self) -> None:
        try:
            product = self.catalog.add(self.name.text(), self.price.text(), self.call_to_action.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._refresh()
        self.status.setText(f"บันทึก {product['name']} แล้ว")

    def delete_product(self) -> None:
        item = self.items.currentItem()
        if item:
            product = item.data(256)
            self.catalog.delete(product["id"])
            if self.window.current_product and self.window.current_product["id"] == product["id"]:
                self.clear_product()
            self._refresh()

    def apply_product(self) -> None:
        item = self.items.currentItem()
        if not item:
            self.status.setText("เลือกสินค้าก่อน")
            return
        self.window.current_product = item.data(256)
        self.window._live_command(None, self.window.live_character.currentData())
        self.status.setText(f"เลือกป้าย {self.window.current_product['name']} แล้ว; จะแสดงเมื่อภาพ AI ทำงาน")

    def clear_product(self) -> None:
        self.window.current_product = None
        self.window._live_command(None, self.window.live_character.currentData())
        self.status.setText("เอาป้ายออกแล้ว")
