"""Video input, face processing, audio muxing, and playable output checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Callable

import cv2
import imageio_ffmpeg

from .engine import FaceLandmarker, create_engine, ensure_landmarker_model


Progress = Callable[[int, int], None]
StateChange = Callable[[str], None]


class JobCancelled(RuntimeError):
    """User cancelled a render before it was published."""


class JobInterrupted(RuntimeError):
    """User stopped the worker cleanly so it can resume later."""


@dataclass(frozen=True)
class VideoResult:
    path: Path
    frames: int
    fps: float
    width: int
    height: int


def ffmpeg_path() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def verify_video(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 1024:
        return False
    try:
        first = subprocess.run(
            [ffmpeg_path(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
        if first.returncode != 0:
            return False
        duration_budget = max(60, min(3600, path.stat().st_size // 1_000_000 * 4))
        decoded = subprocess.run(
            [ffmpeg_path(), "-v", "error", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0?", "-f", "null", "-"],
            capture_output=True, text=True, timeout=duration_budget,
        )
        return decoded.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def process_video(
    input_path: Path,
    character_path: Path,
    output_path: Path,
    model_cache: Path,
    progress: Progress | None = None,
    control_path: Path | None = None,
    state_change: StateChange | None = None,
) -> VideoResult:
    """Process a video with one character, keeping its audio where present."""
    input_path = input_path.resolve(strict=True)
    character_path = character_path.resolve(strict=True)
    output_path = output_path.resolve()
    if input_path == output_path:
        raise ValueError("ไฟล์ต้นฉบับและผลลัพธ์ต้องเป็นคนละไฟล์")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(input_path))
    if not capture.isOpened():
        raise ValueError(f"เปิดวิดีโอต้นฉบับไม่ได้: {input_path}")
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if fps <= 0 or total < 1 or width < 64 or height < 64:
        capture.release()
        raise ValueError("ข้อมูล FPS เฟรม หรือขนาดวิดีโอไม่ถูกต้อง")
    model_path = ensure_landmarker_model(model_cache)
    landmarker = FaceLandmarker(model_path)
    done = 0
    try:
        engine = create_engine("mediapipe-geometric-v1", character_path, landmarker)
        with tempfile.TemporaryDirectory(prefix="roilook-", dir=output_path.parent) as temp_dir:
            temp = Path(temp_dir)
            silent = temp / "video.mp4"
            writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
            if not writer.isOpened():
                raise RuntimeError("เริ่มเข้ารหัสวิดีโอไม่ได้")
            try:
                while True:
                    if control_path:
                        action = control_path.read_text(encoding="utf-8").strip() if control_path.exists() else "run"
                        if action == "pause":
                            if state_change:
                                state_change("paused")
                            while action == "pause":
                                time.sleep(0.2)
                                action = control_path.read_text(encoding="utf-8").strip() if control_path.exists() else "run"
                            if state_change and action != "cancel":
                                state_change("running")
                        if action == "cancel":
                            raise JobCancelled("ผู้ใช้ยกเลิกงาน")
                        if action == "stop":
                            raise JobInterrupted("หยุดงานเพื่อทำต่อภายหลัง")
                    ok, frame = capture.read()
                    if not ok:
                        break
                    output = engine.swap(frame)
                    writer.write(output)
                    done += 1
                    if progress:
                        progress(done, total)
            finally:
                writer.release()
            if done != total:
                raise RuntimeError(f"อ่านเฟรมได้ {done} จาก {total} เฟรม")
            partial = output_path.with_name(output_path.stem + ".partial.mp4")
            partial.unlink(missing_ok=True)
            command = [
                ffmpeg_path(), "-y", "-v", "error",
                "-i", str(silent), "-i", str(input_path),
                "-map", "0:v:0", "-map", "1:a:0?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
                str(partial),
            ]
            try:
                mux = subprocess.run(command, capture_output=True, text=True)
                if mux.returncode != 0:
                    raise RuntimeError(f"รวมภาพและเสียงไม่สำเร็จ: {mux.stderr[-500:]}")
                if not verify_video(partial):
                    raise RuntimeError("ไฟล์ผลลัพธ์เปิดเล่นหรือตรวจถอดรหัสไม่ได้")
                partial.replace(output_path)
            finally:
                partial.unlink(missing_ok=True)
    finally:
        capture.release()
        landmarker.close()
    return VideoResult(output_path, done, fps, width, height)
