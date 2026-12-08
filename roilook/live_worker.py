"""Bounded latest-frame live pipeline in a separate process.

The live worker emits only transformed video. Audio is intentionally routed to
OBS once, directly from the microphone, to avoid a duplicate audio path.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import threading
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .engine import FaceLandmarker, FaceNotFound, create_engine, ensure_landmarker_model
from .formatting import OUTPUT_SIZES, compose
from .commerce import render_product_card


def _atomic_bytes(path: Path, content: bytes) -> bool:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(content)
    for _ in range(20):
        try:
            os.replace(temp, path)
            return True
        except PermissionError:
            # Windows may briefly lock a file while Qt reads its previous frame.
            time.sleep(0.01)
    temp.unlink(missing_ok=True)
    return False


def _slate(width: int, height: int, message: str) -> np.ndarray:
    image = Image.new("RGB", (width, height), (16, 30, 56))
    draw = ImageDraw.Draw(image)
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "LeelawUI.ttf"
    font = ImageFont.truetype(str(font_path), max(22, width // 18)) if font_path.exists() else ImageFont.load_default()
    bounds = draw.textbbox((0, 0), message, font=font)
    draw.text(((width - (bounds[2] - bounds[0])) / 2, (height - (bounds[3] - bounds[1])) / 2), message, font=font, fill="white")
    return cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)


def _write_slates(output_dir: Path, message: str) -> None:
    slate = _slate(512, 512, message)
    for name, frame in (
        ("output.jpg", slate),
        ("output-vertical.jpg", compose(slate, *OUTPUT_SIZES["vertical"])),
        ("output-horizontal.jpg", compose(slate, *OUTPUT_SIZES["horizontal"])),
    ):
        ok, encoded = cv2.imencode(".jpg", frame)
        if ok:
            _atomic_bytes(output_dir / name, encoded.tobytes())


class LatestFrameReader:
    def __init__(self, source: str):
        self.source = int(source) if source.isdecimal() else source
        self.capture = cv2.VideoCapture(self.source)
        if not self.capture.isOpened():
            raise ValueError("เปิดแหล่งภาพสดไม่ได้")
        self.capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.is_file = not isinstance(self.source, int)
        self.input_fps = max(float(self.capture.get(cv2.CAP_PROP_FPS)), 1.0)
        self.lock = threading.Lock()
        self.frame: np.ndarray | None = None
        self.timestamp = 0.0
        self.sequence = 0
        self.error: str | None = None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _run(self) -> None:
        while not self.stop_event.is_set():
            started = time.monotonic()
            ok, frame = self.capture.read()
            if not ok:
                if self.is_file:
                    self.capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                self.error = "กล้องหยุดส่งภาพ"
                break
            with self.lock:
                self.frame = frame
                self.timestamp = time.monotonic()
                self.sequence += 1
            if self.is_file:
                self.stop_event.wait(max(0, 1 / self.input_fps - (time.monotonic() - started)))

    def latest(self) -> tuple[np.ndarray | None, float, int]:
        with self.lock:
            return (self.frame.copy() if self.frame is not None else None, self.timestamp, self.sequence)

    def close(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=2)
        self.capture.release()


def _read_control(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"action": "run"}


def run(source: str, character: Path, output_dir: Path, model_cache: Path, control_path: Path) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_slates(output_dir, "กำลังเริ่ม")
    reader = LatestFrameReader(source)
    landmarker = FaceLandmarker(ensure_landmarker_model(model_cache))
    engine = create_engine("mediapipe-geometric-v1", character, landmarker)
    reader.start()
    last_sequence = -1
    rendered = 0
    fps_window_start = time.monotonic()
    current_fps = 0.0
    status_path = output_dir / "status.json"
    image_path = output_dir / "output.jpg"
    vertical_path = output_dir / "output-vertical.jpg"
    horizontal_path = output_dir / "output-horizontal.jpg"
    original_path = output_dir / "original.jpg"
    current_character = str(character.resolve())
    try:
        while True:
            control = _read_control(control_path)
            if control.get("action") == "stop":
                return 0
            frame, captured_at, sequence = reader.latest()
            if frame is None:
                if reader.error:
                    frame = np.zeros((512, 512, 3), dtype=np.uint8)
                    captured_at = time.monotonic()
                    sequence = last_sequence + 1
                else:
                    time.sleep(0.05)
                    continue
            height, width = frame.shape[:2]
            requested = control.get("character", current_character)
            if requested != current_character:
                try:
                    engine = create_engine("mediapipe-geometric-v1", Path(requested), landmarker)
                    current_character = requested
                except Exception:
                    # Keep the last valid character; never expose the camera as fallback.
                    pass
            reason = ""
            if reader.error:
                output = _slate(width, height, "กล้องขัดข้อง")
                reason = "camera_error"
            elif control.get("action") == "pause":
                output = _slate(width, height, "พักภาพ")
                reason = "paused"
            elif sequence == last_sequence and time.monotonic() - captured_at > 2:
                output = _slate(width, height, "ภาพขาด")
                reason = "stale"
            elif sequence == last_sequence:
                time.sleep(0.01)
                continue
            else:
                try:
                    output = engine.swap(frame)
                    reason = "ready"
                except FaceNotFound:
                    output = _slate(width, height, "ไม่พบใบหน้า")
                    reason = "face_missing"
                except Exception:
                    output = _slate(width, height, "AI ขัดข้อง")
                    reason = "engine_error"
            dropped_frames = max(0, sequence - last_sequence - 1) if last_sequence >= 0 else 0
            last_sequence = sequence
            if reason == "ready":
                rendered += 1
            elapsed = time.monotonic() - fps_window_start
            if elapsed >= 1:
                current_fps = rendered / elapsed
                fps_window_start = time.monotonic()
                rendered = 0
            encoded_ok, encoded = cv2.imencode(".jpg", output, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if encoded_ok:
                _atomic_bytes(image_path, encoded.tobytes())
            for mode, path in (("vertical", vertical_path), ("horizontal", horizontal_path)):
                canvas = compose(output, *OUTPUT_SIZES[mode])
                if reason == "ready" and isinstance(control.get("product"), dict):
                    canvas = render_product_card(canvas, control["product"])
                ok, content = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 82])
                if ok:
                    _atomic_bytes(path, content.tobytes())
            original_ok, original = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if original_ok:
                _atomic_bytes(original_path, original.tobytes())
            status = {
                "state": reason,
                "fps": round(current_fps, 1),
                "latency_ms": round((time.monotonic() - captured_at) * 1000),
                "sequence": sequence,
                "dropped_frames": dropped_frames,
                "captured_monotonic_ns": round(captured_at * 1_000_000_000),
                "published_monotonic_ns": time.monotonic_ns(),
                "updated_at": time.time(),
                "width": width,
                "height": height,
                "product": str(control.get("product", {}).get("name", "")) if reason == "ready" and isinstance(control.get("product"), dict) else "",
            }
            _atomic_bytes(status_path, json.dumps(status).encode("utf-8"))
            if reason != "ready":
                time.sleep(0.1)
    finally:
        reader.close()
        landmarker.close()
        original_path.unlink(missing_ok=True)
        _write_slates(output_dir, "พักภาพ")
        _atomic_bytes(status_path, json.dumps({"state": "stopped", "updated_at": time.time(), "fps": 0, "latency_ms": 0}).encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, help="camera number or video path")
    parser.add_argument("--character", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model-cache", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    args = parser.parse_args()
    return run(args.source, args.character, args.output_dir, args.model_cache, args.control)


if __name__ == "__main__":
    raise SystemExit(main())
