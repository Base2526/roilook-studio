"""Aspect-ratio canvases and guides; input is always the transformed frame."""

from __future__ import annotations

import cv2
import numpy as np


OUTPUT_SIZES = {"vertical": (540, 960), "horizontal": (960, 540)}


def compose(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    """Fit all content onto a canvas with a blurred extension behind it."""
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("ต้องใช้ภาพสีสามช่อง")
    source_h, source_w = frame.shape[:2]
    if min(source_w, source_h, width, height) < 1:
        raise ValueError("ขนาดภาพไม่ถูกต้อง")
    background = cv2.GaussianBlur(cv2.resize(frame, (width, height)), (0, 0), 25)
    factor = min(width / source_w, height / source_h)
    resized = cv2.resize(frame, (max(1, round(source_w * factor)), max(1, round(source_h * factor))))
    x = (width - resized.shape[1]) // 2
    y = (height - resized.shape[0]) // 2
    background[y:y + resized.shape[0], x:x + resized.shape[1]] = resized
    return background


def safe_rect(width: int, height: int) -> tuple[int, int, int, int]:
    return round(width * 0.08), round(height * 0.12), round(width * 0.92), round(height * 0.88)


def with_safe_guide(frame: np.ndarray) -> np.ndarray:
    preview = frame.copy()
    height, width = preview.shape[:2]
    left, top, right, bottom = safe_rect(width, height)
    cv2.rectangle(preview, (left, top), (right, bottom), (45, 210, 95), 2)
    return preview
