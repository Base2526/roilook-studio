"""Optional CPU stress check: render 100 one-frame synthetic outputs."""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from roilook.batch import create_manifest, run_manifest
from roilook.media import ffmpeg_path, verify_video


class ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def peak_working_set_mb() -> float:
    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
    if not ok:
        raise OSError("GetProcessMemoryInfo failed")
    return round(counters.PeakWorkingSetSize / (1024 * 1024), 1)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="roilook-100-") as directory:
        temp = Path(directory)
        source = temp / "source.mp4"
        subprocess.run([
            ffmpeg_path(), "-y", "-v", "error", "-i", str(root / "assets/demo/source-with-audio.mp4"),
            "-frames:v", "1", "-t", "0.1", "-c:v", "libx264", "-c:a", "aac", str(source),
        ], check=True)
        faces = []
        for index in range(100):
            face = temp / f"character-{index + 1:03d}.png"
            shutil.copy2(root / f"assets/demo/portrait-{index % 11 + 2}.png", face)
            faces.append(face)
        manifest = temp / "jobs.json"
        create_manifest(source, faces, temp / "outputs", manifest)
        started = time.monotonic()
        data = run_manifest(manifest, root / ".roilook/models")
        successful = sum(job["status"] == "completed" and verify_video(Path(job["output"])) for job in data["jobs"])
        result = {
            "successful": successful,
            "total": len(data["jobs"]),
            "seconds": round(time.monotonic() - started, 1),
            "peak_working_set_mb": peak_working_set_mb(),
            "source": "one-frame synthetic video",
        }
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if successful != 100:
            raise AssertionError(result)


if __name__ == "__main__":
    main()
