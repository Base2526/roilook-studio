"""CPU face transfer using ML landmarks and geometric image warping.

This is a deliberately honest first engine: it transfers face pixels, not hair,
clothing, body shape, or a generative identity model.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request
from typing import Protocol

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision


MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
MODEL_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
FACE_OVAL = [
    10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288,
    397, 365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136,
    172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
]
FEATURE_POINTS = [
    1, 4, 5, 6, 9, 13, 14, 17, 33, 61, 78, 95, 98, 133, 168,
    195, 197, 263, 291, 308, 326, 327, 362, 468, 473,
]


class FaceNotFound(ValueError):
    """A usable single face was not found in an input frame."""


class FaceEngine(Protocol):
    """Adapter contract for replacing the CPU engine later."""

    def swap(self, target_bgr: np.ndarray) -> np.ndarray: ...


def ensure_landmarker_model(cache_dir: Path) -> Path:
    """Download Google's official model to a local cache, verifying its hash."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / "face_landmarker.float16.v1.task"
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == MODEL_SHA256:
        return target
    with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".download", delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        urllib.request.urlretrieve(MODEL_URL, temp_path)
        digest = hashlib.sha256(temp_path.read_bytes()).hexdigest()
        if digest != MODEL_SHA256:
            raise ValueError(f"MediaPipe model checksum mismatch: {digest}")
        os.replace(temp_path, target)
    finally:
        temp_path.unlink(missing_ok=True)
    return target


class FaceLandmarker:
    def __init__(self, model_path: Path):
        options = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(options)

    def close(self) -> None:
        self._landmarker.close()

    def detect(self, frame_bgr: np.ndarray) -> np.ndarray:
        height, width = frame_bgr.shape[:2]
        # Screen recordings often place a small portrait video inside a wide
        # desktop frame. Retry portrait regions if the full frame misses it.
        crop_width = min(width, round(height * 9 / 16))
        regions = [(0, width)]
        if width > height and crop_width < width:
            space = width - crop_width
            regions.extend((offset, offset + crop_width) for offset in (space // 2, space // 4, space * 3 // 4))
        for left, right in regions:
            image = mp.Image(
                image_format=mp.ImageFormat.SRGB,
                data=cv2.cvtColor(frame_bgr[:, left:right], cv2.COLOR_BGR2RGB),
            )
            result = self._landmarker.detect(image)
            if len(result.face_landmarks) == 1:
                return np.asarray(
                    [(p.x * (right - left) + left, p.y * height) for p in result.face_landmarks[0]],
                    dtype=np.float32,
                )
        raise FaceNotFound("ไม่พบใบหน้าเดี่ยวที่ใช้แปลงภาพได้")


def _selected_indices(point_count: int) -> list[int]:
    return sorted((set(range(0, min(point_count, 468), 8)) | set(FACE_OVAL) | set(FEATURE_POINTS)) & set(range(point_count)))


def _triangles(points: np.ndarray, indices: list[int], width: int, height: int) -> list[tuple[int, int, int]]:
    selected = points[indices]
    subdiv = cv2.Subdiv2D((0, 0, width, height))
    for x, y in selected:
        subdiv.insert((float(np.clip(x, 1, width - 2)), float(np.clip(y, 1, height - 2))))
    triangles: set[tuple[int, int, int]] = set()
    for raw in subdiv.getTriangleList():
        corners = raw.reshape(3, 2)
        local_ids = []
        for corner in corners:
            distances = np.sum((selected - corner) ** 2, axis=1)
            match = int(np.argmin(distances))
            if distances[match] > 9:
                break
            local_ids.append(match)
        if len(local_ids) == 3 and len(set(local_ids)) == 3:
            triangles.add(tuple(indices[i] for i in local_ids))
    return sorted(triangles)


class GeometricFaceEngine:
    """Transfer an authorized source face onto one face in a target frame."""

    def __init__(self, source_path: Path, landmarker: FaceLandmarker):
        self.source = cv2.imread(str(source_path))
        if self.source is None:
            raise ValueError(f"อ่านภาพคาแรกเตอร์ไม่ได้: {source_path}")
        self.landmarker = landmarker
        self.source_points = landmarker.detect(self.source)
        h, w = self.source.shape[:2]
        self.triangles = _triangles(self.source_points, _selected_indices(len(self.source_points)), w, h)
        if len(self.triangles) < 25:
            raise FaceNotFound("จุดบนใบหน้าคาแรกเตอร์ไม่เพียงพอ")

    def swap(self, target_bgr: np.ndarray) -> np.ndarray:
        target_points = self.landmarker.detect(target_bgr)
        height, width = target_bgr.shape[:2]
        warped = np.zeros_like(target_bgr)
        for ids in self.triangles:
            src_tri = np.float32(self.source_points[list(ids)])
            dst_tri = np.float32(target_points[list(ids)])
            src_rect = cv2.boundingRect(src_tri)
            dst_rect = cv2.boundingRect(dst_tri)
            sx, sy, sw, sh = src_rect
            dx, dy, dw, dh = dst_rect
            if min(sw, sh, dw, dh) <= 0 or dx < 0 or dy < 0 or dx + dw > width or dy + dh > height:
                continue
            source_crop = self.source[sy:sy + sh, sx:sx + sw]
            if source_crop.shape[:2] != (sh, sw):
                continue
            src_local = src_tri - np.float32([sx, sy])
            dst_local = dst_tri - np.float32([dx, dy])
            transform = cv2.getAffineTransform(src_local, dst_local)
            patch = cv2.warpAffine(source_crop, transform, (dw, dh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
            triangle_mask = np.zeros((dh, dw), dtype=np.uint8)
            cv2.fillConvexPoly(triangle_mask, np.int32(np.round(dst_local)), 255)
            region = warped[dy:dy + dh, dx:dx + dw]
            cv2.copyTo(patch, triangle_mask, region)
        oval = np.int32(np.round(target_points[FACE_OVAL]))
        mask = np.zeros((height, width), dtype=np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(oval), 255)
        mask = cv2.erode(mask, np.ones((5, 5), np.uint8))
        x, y, w, h = cv2.boundingRect(mask)
        if w == 0 or h == 0:
            raise FaceNotFound("ไม่พบพื้นที่ใบหน้าสำหรับผสานภาพ")
        center = (x + w // 2, y + h // 2)
        return cv2.seamlessClone(warped, target_bgr, mask, center, cv2.NORMAL_CLONE)


def create_engine(name: str, source_path: Path, landmarker: FaceLandmarker) -> FaceEngine:
    if name == "mediapipe-geometric-v1":
        return GeometricFaceEngine(source_path, landmarker)
    raise ValueError(f"ไม่รู้จัก AI engine: {name}")
