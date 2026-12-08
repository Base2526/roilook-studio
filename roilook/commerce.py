"""Local product cards for the transformed live output."""

from __future__ import annotations

import json
import os
from pathlib import Path
import uuid

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .formatting import safe_rect
from .library import app_data_dir


class ProductCatalog:
    def __init__(self, path: Path | None = None):
        self.path = path or app_data_dir() / "products.json"

    def list(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data["products"] if isinstance(data["products"], list) else []
        except (OSError, ValueError, KeyError):
            return []

    def _save(self, products: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": 1, "products": products}, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def add(self, name: str, price: str, call_to_action: str) -> dict:
        name, price, call_to_action = (value.strip() for value in (name, price, call_to_action))
        if not name or not price:
            raise ValueError("ระบุชื่อสินค้าและราคา")
        if any(len(value) > 80 for value in (name, price, call_to_action)):
            raise ValueError("ข้อความแต่ละช่องต้องไม่เกิน 80 ตัวอักษร")
        item = {"id": uuid.uuid4().hex, "name": name, "price": price, "call_to_action": call_to_action}
        products = self.list()
        products.append(item)
        self._save(products)
        return item

    def delete(self, identifier: str) -> None:
        self._save([item for item in self.list() if item.get("id") != identifier])


def render_product_card(frame: np.ndarray, product: dict) -> np.ndarray:
    """Draw sale text inside the center safe area of an AI-only canvas."""
    if not product or not product.get("name"):
        return frame
    height, width = frame.shape[:2]
    left, top, right, bottom = safe_rect(width, height)
    card_height = min(round(height * 0.21), bottom - top)
    card_top = bottom - card_height
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    image = Image.fromarray(rgb).convert("RGBA")
    layer = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle((left, card_top, right, bottom), radius=max(8, width // 60), fill=(12, 25, 48, 225))
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/LeelawUI.ttf"
    font_size = max(16, round(height * 0.029))
    font = ImageFont.truetype(str(font_path), font_size) if font_path.is_file() else ImageFont.load_default()
    lines = [str(product.get("name", "")), str(product.get("price", "")), str(product.get("call_to_action", ""))]
    line_height = card_height / 3
    for index, value in enumerate(lines):
        if not value:
            continue
        # Fit long product names instead of spilling into platform UI margins.
        while value and draw.textbbox((0, 0), value, font=font)[2] > right - left - 24:
            value = value[:-1]
        draw.text((left + 12, card_top + index * line_height + max(1, (line_height - font_size) / 2)), value, font=font, fill=(255, 255, 255, 255))
    image = Image.alpha_composite(image, layer).convert("RGB")
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
