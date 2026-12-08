"""Local hardware checks and a synthetic face-engine benchmark without media logs."""

from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import time

import cv2

from .engine import FaceLandmarker, create_engine, ensure_landmarker_model


def _gpu_names() -> list[str]:
    if os.name != "nt":
        return []
    command = ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=12)
        if result.returncode != 0 or not result.stdout.strip():
            return []
        value = json.loads(result.stdout)
        return [value] if isinstance(value, str) else [str(item) for item in value]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def _memory_gb() -> float | None:
    if os.name != "nt":
        return None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total_physical", ctypes.c_ulonglong), ("available_physical", ctypes.c_ulonglong), ("total_page", ctypes.c_ulonglong), ("available_page", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong), ("available_extended", ctypes.c_ulonglong)]

    state = MemoryStatus()
    state.length = ctypes.sizeof(state)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        return None
    return round(state.total_physical / 1024**3, 1)


def probe_environment(data_dir: Path, output_dir: Path) -> dict:
    """Return only non-sensitive diagnostics; never include file paths or credentials."""
    data_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    cameras = []
    for index in range(3):
        capture = cv2.VideoCapture(index, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
        if capture.isOpened():
            ok, _frame = capture.read()
            if ok:
                cameras.append(index)
        capture.release()
    with socket.socket() as connection:
        connection.settimeout(0.5)
        obs_listening = connection.connect_ex(("127.0.0.1", 4455)) == 0
    return {
        "platform": platform.system(),
        "cpu": platform.processor() or platform.machine(),
        "logical_processors": os.cpu_count(),
        "memory_gb": _memory_gb(),
        "gpu_names": _gpu_names(),
        "data_free_gb": round(shutil.disk_usage(data_dir).free / 1024**3, 1),
        "output_free_gb": round(shutil.disk_usage(output_dir).free / 1024**3, 1),
        "camera_indices_working": cameras,
        "obs_websocket_listening": obs_listening,
        "model_cached": (data_dir / "models/face_landmarker.float16.v1.task").is_file(),
    }


def benchmark_demo(source: Path, character: Path, model_cache: Path, frames: int = 10) -> dict:
    """Measure CPU inference on the bundled synthetic sample, not camera FPS."""
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise ValueError("เปิดคลิปตัวอย่างไม่ได้")
    landmarker = FaceLandmarker(ensure_landmarker_model(model_cache))
    try:
        engine = create_engine("mediapipe-geometric-v1", character, landmarker)
        elapsed = []
        dimensions = None
        for _ in range(frames):
            ok, frame = capture.read()
            if not ok:
                capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = capture.read()
            if not ok:
                raise ValueError("อ่านเฟรมตัวอย่างไม่ได้")
            dimensions = [int(frame.shape[1]), int(frame.shape[0])]
            started = time.monotonic()
            engine.swap(frame)
            elapsed.append(time.monotonic() - started)
        return {"sample": "bundled synthetic video", "frames": len(elapsed), "resolution": dimensions, "inference_fps": round(len(elapsed) / sum(elapsed), 1), "mean_inference_ms": round(sum(elapsed) / len(elapsed) * 1000), "backend": "CPU MediaPipe geometric"}
    finally:
        capture.release()
        landmarker.close()
