"""CPU preflight and local handoff for future whole-person video rendering.

This module does not generate or replace a person. It prepares reproducible
inputs and checks whether a pose-driven backend has enough visible motion.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import urllib.request
import uuid

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision
import numpy as np


POSE_MODEL_URL = (
    "https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Lite/"
    "resolve/main/pose_landmarker_lite.task"
)
POSE_MODEL_SHA256 = "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"
POSE_MODEL_BYTES = 5_777_746
CONNECTIONS = ((11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
               (11, 23), (12, 24), (23, 24), (23, 25), (25, 27),
               (24, 26), (26, 28))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ensure_pose_model(cache_dir: Path) -> Path:
    """Download only the public model, and reject changed or partial bytes."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / "pose_landmarker_lite.task"
    if target.is_file() and target.stat().st_size == POSE_MODEL_BYTES and _sha256(target) == POSE_MODEL_SHA256:
        return target
    with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".download", delete=False) as stream:
        temp = Path(stream.name)
        try:
            with urllib.request.urlopen(POSE_MODEL_URL, timeout=60) as response:
                payload = response.read(POSE_MODEL_BYTES + 1)
                if len(payload) != POSE_MODEL_BYTES:
                    raise ValueError("ขนาดโมเดลตรวจท่าทางไม่ตรงกับรุ่นที่กำหนด")
                stream.write(payload)
        except Exception:
            temp.unlink(missing_ok=True)
            raise
    try:
        if temp.stat().st_size != POSE_MODEL_BYTES or _sha256(temp) != POSE_MODEL_SHA256:
            raise ValueError("ไฟล์โมเดลตรวจท่าทางไม่ตรงกับ SHA-256 ที่กำหนด")
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def _pose_result(landmarker, frame_bgr: np.ndarray):
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    return landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))


def _visible(landmarks, index: int) -> bool:
    point = landmarks[index]
    return (point.visibility >= 0.5 and point.presence >= 0.5
            and 0.02 <= point.x <= 0.98 and 0.02 <= point.y <= 0.98)


def _pose_metrics(result) -> dict:
    if not result.pose_landmarks:
        return {"people": 0, "shoulders": False, "arms": False,
                "elbows": False, "one_wrist": False, "wrists": False,
                "hips": False, "legs": False}
    landmarks = result.pose_landmarks[0]
    return {
        "people": len(result.pose_landmarks),
        "shoulders": all(_visible(landmarks, i) for i in (11, 12)),
        "arms": all(_visible(landmarks, i) for i in (13, 14, 15, 16)),
        "elbows": all(_visible(landmarks, i) for i in (13, 14)),
        "one_wrist": any(_visible(landmarks, i) for i in (15, 16)),
        "wrists": all(_visible(landmarks, i) for i in (15, 16)),
        "hips": all(_visible(landmarks, i) for i in (23, 24)),
        "legs": all(_visible(landmarks, i) for i in (25, 26, 27, 28)),
    }


def _thumbnail(frame: np.ndarray, result, label: str) -> np.ndarray:
    height, width = frame.shape[:2]
    overlay = frame.copy()
    if result.pose_landmarks:
        points = result.pose_landmarks[0]
        for first, second in CONNECTIONS:
            if _visible(points, first) and _visible(points, second):
                a, b = points[first], points[second]
                cv2.line(overlay, (round(a.x * width), round(a.y * height)),
                         (round(b.x * width), round(b.y * height)), (40, 230, 80), 3)
    canvas = np.full((320, 240, 3), 235, dtype=np.uint8)
    factor = min(240 / width, 285 / height)
    resized = cv2.resize(overlay, (max(1, round(width * factor)), max(1, round(height * factor))))
    left = (240 - resized.shape[1]) // 2
    top = 35 + (285 - resized.shape[0]) // 2
    canvas[top:top + resized.shape[0], left:left + resized.shape[1]] = resized
    cv2.putText(canvas, label, (8, 25), cv2.FONT_HERSHEY_SIMPLEX, .55, (15, 30, 60), 1)
    return canvas


def _arm_readiness(samples: list[dict], seen: int, mode: str) -> tuple[int, int, int, list[str], list[str]]:
    """Allow an obscured hand in upper-body product demos, but flag the risk."""
    full_arms = sum(item["arms"] for item in samples)
    elbows = sum(item["elbows"] for item in samples)
    one_wrist = sum(item["one_wrist"] for item in samples)
    errors: list[str] = []
    warnings: list[str] = []
    if seen and mode == "upper_body":
        if one_wrist < seen * .5 and elbows < seen * .8:
            errors.append("เห็นท่าทางแขน/มือไม่พอสำหรับงานช่วงบน")
        elif full_arms < seen * .5:
            warnings.append("มือหรือแขนบางช่วงถูกบัง/หลุดกรอบ ต้องตรวจมือและสินค้าในผลเรนเดอร์ทุกช่วง")
    elif seen and full_arms < seen * .5:
        errors.append("มือหรือแขนผู้ขายเห็นไม่ชัดในหลายเฟรม")
    return full_arms, elbows, one_wrist, errors, warnings


def analyze_inputs(video: Path, character: Path, mode: str, model_cache: Path,
                   max_samples: int = 12) -> tuple[dict, bytes]:
    """Sample a real video and reference image; return metadata and a local preview."""
    if mode not in {"upper_body", "full_body"}:
        raise ValueError("รูปแบบงานไม่ถูกต้อง")
    video = video.resolve(strict=True)
    character = character.resolve(strict=True)
    if max_samples < 2 or max_samples > 30:
        raise ValueError("จำนวนเฟรมตัวอย่างต้องอยู่ระหว่าง 2 ถึง 30")
    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise ValueError("เปิดคลิปต้นฉบับไม่ได้")
    count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if count < 2 or fps <= 0 or min(width, height) < 128:
        capture.release()
        raise ValueError("คลิปต้องมีอย่างน้อย 2 เฟรม พร้อม FPS และขนาดภาพที่ถูกต้อง")
    image_bytes = np.fromfile(str(character), dtype=np.uint8)
    reference = cv2.imdecode(image_bytes, cv2.IMREAD_COLOR)
    if reference is None or min(reference.shape[:2]) < 128:
        capture.release()
        raise ValueError("ภาพคาแรกเตอร์ต้องเปิดได้และมีขนาดอย่างน้อย 128×128")
    try:
        model = ensure_pose_model(model_cache)
        options = vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model)),
            running_mode=vision.RunningMode.IMAGE, num_poses=2,
            # The current Windows MediaPipe build aborts natively on some
            # portrait frames when segmentation output is requested.
            output_segmentation_masks=False,
        )
    except Exception:
        capture.release()
        raise
    thumbs: list[np.ndarray] = []
    samples: list[dict] = []
    try:
        with vision.PoseLandmarker.create_from_options(options) as landmarker:
            reference_result = _pose_result(landmarker, reference)
            reference_metrics = _pose_metrics(reference_result)
            thumbs.append(_thumbnail(reference, reference_result, "REFERENCE"))
            positions = sorted({round(i * (count - 1) / (min(max_samples, count) - 1))
                                for i in range(min(max_samples, count))})
            for position in positions:
                capture.set(cv2.CAP_PROP_POS_FRAMES, position)
                ok, frame = capture.read()
                if not ok:
                    continue
                result = _pose_result(landmarker, frame)
                metrics = _pose_metrics(result)
                metrics["second"] = round(position / fps, 2)
                samples.append(metrics)
                if len(thumbs) < 5:
                    thumbs.append(_thumbnail(frame, result, f"{position / fps:.1f}s"))
    finally:
        capture.release()
    if not samples:
        raise ValueError("อ่านเฟรมตัวอย่างจากคลิปไม่ได้")
    warnings: list[str] = []
    errors: list[str] = []
    seen = sum(item["people"] > 0 for item in samples)
    if not reference_metrics["people"]:
        errors.append("ไม่พบท่าทางคนในภาพคาแรกเตอร์")
    if not seen:
        errors.append("ไม่พบคนในเฟรมตัวอย่างของคลิป")
    if seen < len(samples) * .8:
        errors.append("คลิปมีช่วงที่ไม่พบคนมาก ควรตัดเฉพาะช่วงผู้ขายก่อนสร้างงาน")
    if any(item["people"] > 1 for item in samples):
        errors.append("พบคนมากกว่าหนึ่งคน เอนจินที่เตรียมไว้รองรับผู้ขายคนเดียว")
    if not reference_metrics["shoulders"]:
        errors.append("ภาพคาแรกเตอร์เห็นไหล่ไม่ครบ")
    if not reference_metrics["arms"]:
        errors.append("ภาพคาแรกเตอร์เห็นแขนหรือมือไม่ครบ")
    if mode == "full_body" and not reference_metrics["legs"]:
        errors.append("ภาพคาแรกเตอร์ไม่เห็นขาจนถึงข้อเท้า เหมาะกับช่วงบนมากกว่า")
    full_arms, elbows, one_wrist, arm_errors, arm_warnings = _arm_readiness(samples, seen, mode)
    errors.extend(arm_errors)
    warnings.extend(arm_warnings)
    if mode == "full_body" and seen and sum(item["legs"] for item in samples) < seen * .8:
        errors.append("คลิปไม่เห็นขาจนถึงข้อเท้าในหลายเฟรม")
    if width < 720 or height < 720:
        warnings.append("ความละเอียดต้นฉบับต่ำกว่า 720 พิกเซลในอย่างน้อยหนึ่งด้าน")
    if min(reference.shape[:2]) < 512:
        warnings.append("ภาพคาแรกเตอร์มีด้านสั้นต่ำกว่า 512 พิกเซล ผลเรนเดอร์อาจไม่คมและหน้าตาไม่คงที่")
    report = {
        "schema": "roilook-fullbody-preflight-v1",
        "mode": mode,
        "video": {"width": width, "height": height, "fps_estimate": round(fps, 3),
                  "frame_count_estimate": count, "duration_seconds_estimate": round(count / fps, 2)},
        "reference": {"width": reference.shape[1], "height": reference.shape[0], **reference_metrics},
        "sampled_frames": len(samples),
        "person_detected_frames": seen,
        "arms_visible_frames": full_arms,
        "elbows_visible_frames": elbows,
        "some_hand_visible_frames": one_wrist,
        "legs_visible_frames": sum(item["legs"] for item in samples),
        "samples": samples,
        "warnings": warnings,
        "errors": errors,
        "preflight_passed": not errors,
        "render_status": "not_run_requires_gpu_backend",
    }
    while len(thumbs) < 5:
        thumbs.append(np.full((320, 240, 3), 235, dtype=np.uint8))
    contact = np.hstack(thumbs)
    ok, encoded = cv2.imencode(".jpg", contact, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise RuntimeError("สร้างภาพตรวจท่าทางไม่ได้")
    return report, encoded.tobytes()


def create_local_bundle(video: Path, character: Path, mode: str, model_cache: Path,
                        destination: Path) -> Path:
    """Copy private inputs into a local, checksum-verified handoff folder only."""
    report, preview = analyze_inputs(video, character, mode, model_cache)
    if report["errors"]:
        raise ValueError("ข้อมูลยังไม่พร้อม: " + "; ".join(report["errors"]))
    video = video.resolve(strict=True)
    character = character.resolve(strict=True)
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    final = destination / ("roilook-fullbody-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
    with tempfile.TemporaryDirectory(prefix=".roilook-preparing-", dir=destination) as temporary:
        staging = Path(temporary)
        source_copy = staging / ("source" + video.suffix.lower())
        character_copy = staging / ("character" + character.suffix.lower())
        shutil.copy2(video, source_copy)
        shutil.copy2(character, character_copy)
        if _sha256(source_copy) != _sha256(video) or _sha256(character_copy) != _sha256(character):
            raise IOError("ไฟล์ที่คัดลอกไม่ตรงกับต้นฉบับ")
        (staging / "pose-preview.jpg").write_bytes(preview)
        manifest = {
            "schema": "roilook-fullbody-job-v1",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "backend_candidate": "wan2.2-animate-14b-replacement",
            "status": "awaiting_gpu_backend",
            "uploaded": False,
            "inputs": {
                "source": {"file": source_copy.name, "sha256": _sha256(source_copy)},
                "character": {"file": character_copy.name, "sha256": _sha256(character_copy)},
            },
            "preflight": report,
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(staging, final)
    return final


def verify_local_bundle(folder: Path) -> dict:
    """Verify the files before a future GPU worker imports this handoff."""
    root = folder.resolve(strict=True)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != "roilook-fullbody-job-v1":
        raise ValueError("เวอร์ชันชุดงานเปลี่ยนทั้งตัวไม่รองรับ")
    if manifest.get("status") != "awaiting_gpu_backend" or manifest.get("uploaded") is not False:
        raise ValueError("สถานะชุดงานไม่ตรงกับงานที่เตรียมในเครื่อง")
    if manifest.get("mode") not in {"upper_body", "full_body"} or not manifest.get("preflight", {}).get("preflight_passed"):
        raise ValueError("ชุดงานยังไม่ผ่านการตรวจท่าทาง")
    for key in ("source", "character"):
        item = manifest["inputs"][key]
        path = (root / item["file"]).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("พาธไฟล์ในชุดงานออกนอกโฟลเดอร์")
        if _sha256(path) != item["sha256"]:
            raise ValueError("SHA-256 ของไฟล์ในชุดงานไม่ตรง")
    return manifest
