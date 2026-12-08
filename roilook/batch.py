"""Persistent sequential batch jobs, intended to run outside the desktop UI."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import unicodedata
from typing import Callable

from .media import JobCancelled, JobInterrupted, process_video, verify_video


Event = Callable[[dict], None]


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _safe_name(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or unicodedata.category(ch).startswith("M") or ch in "-_." else "-" for ch in value).strip("-.")
    return safe[:60] or "character"


def create_manifest(
    input_path: Path,
    characters: list[Path],
    output_dir: Path,
    manifest_path: Path,
    details: list[dict] | None = None,
    snapshot: bool = False,
) -> dict:
    if not 1 <= len(characters) <= 100:
        raise ValueError("เลือกคาแรกเตอร์ 1 ถึง 100 แบบ")
    if len({str(p.resolve()) for p in characters}) != len(characters):
        raise ValueError("มีคาแรกเตอร์ซ้ำ")
    if details is not None and len(details) != len(characters):
        raise ValueError("ข้อมูลคาแรกเตอร์ไม่ตรงกับจำนวนภาพ")
    source = input_path.resolve(strict=True)
    output_dir = output_dir.resolve()
    run_tag = _safe_name(manifest_path.stem)[-8:]
    assets_dir = manifest_path.with_suffix(".assets")
    if snapshot:
        assets_dir.mkdir(parents=True, exist_ok=False)
    jobs = []
    for index, character in enumerate(characters, start=1):
        resolved = character.resolve(strict=True)
        detail = details[index - 1] if details else {}
        name = _safe_name(str(detail.get("name") or character.stem))
        version = int(detail.get("version", 1))
        job_character = resolved
        if snapshot:
            job_character = assets_dir / f"{index:03d}{resolved.suffix.lower()}"
            shutil.copy2(resolved, job_character)
        jobs.append({
            "id": index,
            "character": str(job_character),
            "character_original": str(resolved),
            "character_name": str(detail.get("name") or character.stem),
            "character_version": version,
            "output": str(output_dir / f"{_safe_name(source.stem)}-{index:03d}-{name}-r{run_tag}-v{version}.mp4"),
            "status": "pending",
            "progress": 0,
            "error": None,
        })
    data = {"version": 1, "engine": "mediapipe-geometric-v1", "input": str(source), "created_at": _stamp(), "jobs": jobs}
    _save(manifest_path, data)
    return data


def run_manifest(manifest_path: Path, model_cache: Path, emit: Event | None = None, control_path: Path | None = None) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError("เวอร์ชันรายการงานไม่รองรับ")
    if emit is None:
        emit = lambda event: None
    for job in data["jobs"]:
        if job["status"] == "completed" and verify_video(Path(job["output"])):
            continue
        if job["status"] == "cancelled":
            continue
        job["status"] = "running"
        job["error"] = None
        job["started_at"] = _stamp()
        _save(manifest_path, data)
        emit({"type": "job_started", "id": job["id"]})
        def on_progress(done: int, total: int) -> None:
            percent = min(100, round(done * 100 / total))
            if percent != job["progress"]:
                job["progress"] = percent
                emit({"type": "progress", "id": job["id"], "percent": percent})
                if percent % 10 == 0:
                    _save(manifest_path, data)
        def on_state(status: str) -> None:
            job["status"] = status
            _save(manifest_path, data)
            emit({"type": "job_state", "id": job["id"], "status": status})
        try:
            result = process_video(Path(data["input"]), Path(job["character"]), Path(job["output"]), model_cache, on_progress, control_path, on_state)
            job["status"] = "completed"
            job["frames"] = result.frames
            job["fps"] = result.fps
            job["progress"] = 100
            emit({"type": "job_completed", "id": job["id"], "output": job["output"]})
        except JobCancelled as exc:
            job["status"] = "cancelled"
            job["error"] = str(exc)
            emit({"type": "job_cancelled", "id": job["id"]})
        except JobInterrupted:
            job["status"] = "pending"
            job["error"] = None
            emit({"type": "job_interrupted", "id": job["id"]})
        except Exception as exc:
            job["status"] = "failed"
            job["error"] = str(exc)
            emit({"type": "job_failed", "id": job["id"], "error": str(exc)})
        finally:
            job["finished_at"] = _stamp()
            _save(manifest_path, data)
        if job["status"] in {"cancelled", "pending"}:
            break
    return data
