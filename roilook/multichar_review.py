"""Human review and guarded export for offline multi-character renders."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile

from .fullbody import _sha256
from .media import verify_video
from .multichar import _source_in_job, verify_job


CHECKS = ("face_hair", "mouth_audio", "hands_fingers", "product_text",
          "edges_scene", "flicker")


def review_media(job: Path) -> tuple[Path, list[Path], Path]:
    """Return verified source, individual renders, and the comparison draft."""
    root = job.resolve(strict=True)
    manifest = verify_job(root)
    report_path = root / "run-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("schema") != "roilook-multichar-result-v1" or report.get("status") != "completed_needs_visual_review":
        raise ValueError("ยังไม่มีผลเรนเดอร์สำหรับตรวจ")
    comparison = root / "comparison.mp4"
    if (not comparison.is_file() or report.get("comparison_sha256") != _sha256(comparison)
            or not verify_video(comparison)):
        raise ValueError("คลิปตารางเปรียบเทียบไม่ตรงกับรายงานผล")
    name = "product-protected.mp4" if report.get("product_overlay_used") else "roilook-fullbody.mp4"
    videos = []
    for number in range(1, len(manifest["characters"]) + 1):
        path = root / "renders" / f"character-{number:02d}" / name
        if not verify_video(path):
            raise ValueError(f"คลิปคาแรกเตอร์ {number} ถอดรหัสไม่ครบ")
        videos.append(path)
    return _source_in_job(root, manifest), videos, comparison


def save_review(job: Path, assessments: list[dict]) -> dict:
    """Record a deliberate per-character decision; never infer visual quality."""
    root = job.resolve(strict=True)
    _source, videos, comparison = review_media(root)
    if len(assessments) != len(videos):
        raise ValueError("จำนวนผลตรวจไม่ตรงกับจำนวนคาแรกเตอร์")
    entries = []
    for number, (assessment, video) in enumerate(zip(assessments, videos), 1):
        checks = assessment.get("checks", {})
        if not isinstance(checks, dict) or set(checks) != set(CHECKS) or any(type(checks[key]) is not bool for key in CHECKS):
            raise ValueError("ต้องระบุผลตรวจทุกข้อของแต่ละคาแรกเตอร์")
        entries.append({"character": number, "video": video.relative_to(root).as_posix(),
                        "sha256": _sha256(video), "checks": checks,
                        "notes": str(assessment.get("notes", "")).strip()[:2000]})
    approved = all(all(item["checks"].values()) for item in entries)
    record = {
        "schema": "roilook-multichar-review-v1",
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "status": "approved" if approved else "needs_fix",
        "comparison_sha256": _sha256(comparison),
        "characters": entries,
    }
    temporary = root / "review.partial.json"
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, root / "review.json")
    return record


def export_approved(job: Path, output: Path) -> Path:
    """Export only the exact bytes approved after visual review."""
    root = job.resolve(strict=True)
    _source, videos, comparison = review_media(root)
    record = json.loads((root / "review.json").read_text(encoding="utf-8"))
    if record.get("schema") != "roilook-multichar-review-v1" or record.get("status") != "approved":
        raise ValueError("ยังไม่ได้อนุมัติผลตรวจทุกคาแรกเตอร์")
    if record.get("comparison_sha256") != _sha256(comparison):
        raise ValueError("คลิปเปรียบเทียบเปลี่ยนหลังตรวจ")
    entries = record.get("characters", [])
    if len(entries) != len(videos):
        raise ValueError("จำนวนคลิปเปลี่ยนหลังตรวจ")
    for number, (entry, video) in enumerate(zip(entries, videos), 1):
        if (entry.get("character") != number or entry.get("sha256") != _sha256(video)
                or set(entry.get("checks", {})) != set(CHECKS)
                or any(type(entry["checks"][key]) is not bool or
                       not entry["checks"][key] for key in CHECKS)):
            raise ValueError("ผลคาแรกเตอร์เปลี่ยนหลังตรวจ")
    output = output.resolve()
    if output.suffix.lower() != ".mp4" or output in {comparison, *videos}:
        raise ValueError("ปลายทางส่งออกต้องเป็น MP4 แยกจากไฟล์งาน")
    if output.exists():
        raise FileExistsError("ไฟล์ปลายทางมีอยู่แล้ว เลือกชื่อใหม่ก่อนส่งออก")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".partial.mp4", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        shutil.copyfile(comparison, temporary)
        if _sha256(temporary) != record["comparison_sha256"] or not verify_video(temporary):
            raise RuntimeError("ไฟล์ที่คัดลอกไม่ตรงกับผลที่ตรวจ")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output
