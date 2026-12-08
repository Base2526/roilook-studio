"""Offline one-video-to-many-character jobs and comparison video assembly.

The preparation and comparison stages run locally. Character generation uses
the separately provisioned Wan backend on a GPU host, one character at a time.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
from typing import Callable, Sequence
import uuid

import cv2
import numpy as np

from .fullbody import _sha256, create_local_bundle, verify_local_bundle
from .fullbody_backend import run_wan_animation, run_wan_replacement
from .media import ffmpeg_path, verify_video


SCHEMA = "roilook-multichar-job-v1"
Progress = Callable[[int, int, str], None]


def prepare_job(source: Path, characters: Sequence[Path], mode: str,
                model_cache: Path, destination: Path,
                progress: Progress | None = None,
                scene_mode: str = "animation") -> Path:
    """Validate all references and publish an all-or-nothing portable job."""
    if not 1 <= len(characters) <= 8:
        raise ValueError("เลือกภาพคาแรกเตอร์ 1–8 ภาพ")
    if scene_mode not in {"animation", "replacement"}:
        raise ValueError("โหมดฉากต้องเป็น animation หรือ replacement")
    source = source.resolve(strict=True)
    references = [item.resolve(strict=True) for item in characters]
    if len(set(references)) != len(references) or len({_sha256(item) for item in references}) != len(references):
        raise ValueError("ภาพคาแรกเตอร์ต้องไม่ซ้ำกัน")
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    final = destination / ("roilook-multichar-" +
                           datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") +
                           uuid.uuid4().hex[:8])
    with tempfile.TemporaryDirectory(prefix=".roilook-multichar-", dir=destination) as temp:
        staging = Path(temp)
        items = []
        first_source: Path | None = None
        for index, reference in enumerate(references, 1):
            if progress:
                progress(index - 1, len(references), f"ตรวจคาแรกเตอร์ {index}")
            bundle = create_local_bundle(source, reference, mode, model_cache,
                                         staging / "bundles")
            child_manifest = bundle / "manifest.json"
            child = json.loads(child_manifest.read_text(encoding="utf-8"))
            child_source = bundle / child["inputs"]["source"]["file"]
            if first_source is None:
                first_source = child_source
            else:
                # Keep the portable bundle format while using one on-disk source
                # copy on filesystems that support hard links.
                link = child_source.with_name(child_source.name + ".link")
                try:
                    os.link(first_source, link)
                    os.replace(link, child_source)
                except OSError:
                    link.unlink(missing_ok=True)
            child["backend_candidate"] = f"wan2.2-animate-14b-{scene_mode}"
            child_manifest.write_text(json.dumps(child, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
            items.append({"number": index, "bundle": bundle.relative_to(staging).as_posix(),
                          "reference_name": reference.name})
        manifest = {
            "schema": SCHEMA,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "scene_mode": scene_mode,
            "status": "awaiting_gpu_backend",
            "uploaded": False,
            "source_name": source.name,
            "source_sha256": _sha256(source),
            "characters": items,
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(staging, final)
    if progress:
        progress(len(references), len(references), "เตรียมงานเสร็จ")
    return final


def verify_job(folder: Path) -> dict:
    root = folder.resolve(strict=True)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA or manifest.get("uploaded") is not False:
        raise ValueError("รูปแบบงานหลายคาแรกเตอร์ไม่ถูกต้อง")
    characters = manifest.get("characters")
    if not isinstance(characters, list) or not 1 <= len(characters) <= 8:
        raise ValueError("จำนวนคาแรกเตอร์ในงานไม่ถูกต้อง")
    if manifest.get("mode") not in {"upper_body", "full_body"}:
        raise ValueError("ขอบเขตการแปลงไม่ถูกต้อง")
    scene_mode = manifest.get("scene_mode", "replacement")
    if scene_mode not in {"animation", "replacement"}:
        raise ValueError("โหมดฉากไม่ถูกต้อง")
    for index, item in enumerate(characters, 1):
        if item.get("number") != index:
            raise ValueError("ลำดับคาแรกเตอร์ไม่ถูกต้อง")
        bundle = (root / item["bundle"]).resolve(strict=True)
        if not bundle.is_relative_to(root) or not bundle.is_dir():
            raise ValueError("พาธชุดงานออกนอกโฟลเดอร์")
        child = verify_local_bundle(bundle)
        if child["mode"] != manifest["mode"] or child["inputs"]["source"]["sha256"] != manifest["source_sha256"]:
            raise ValueError("คลิปต้นทางในชุดงานไม่ตรงกัน")
        if child.get("backend_candidate") != f"wan2.2-animate-14b-{scene_mode}":
            raise ValueError("โหมดเอนจินของคาแรกเตอร์ไม่ตรงกับชุดงาน")
    return manifest


def _source_in_job(root: Path, manifest: dict) -> Path:
    bundle = root / manifest["characters"][0]["bundle"]
    child = verify_local_bundle(bundle)
    return bundle / child["inputs"]["source"]["file"]


def _completed_render(path: Path, scene_mode: str, retarget: str) -> bool:
    result = path.parent / "render-result.json"
    if not path.is_file() or not result.is_file():
        return False
    try:
        record = json.loads(result.read_text(encoding="utf-8"))
        return (record.get("status") == "completed" and
                record.get("output") == path.name and
                record.get("backend") == f"wan2.2-animate-14b-{scene_mode}" and
                record.get("retarget", "none") == retarget and
                record.get("sha256") == _sha256(path) and verify_video(path))
    except (OSError, ValueError, json.JSONDecodeError):
        return False


def render_job(folder: Path, wan_repo: Path, model_dir: Path,
               process_models: Path, python_executable: str,
               progress: Progress | None = None,
               product_keyframes: Path | None = None,
               retarget: str = "none",
               retry_characters: Sequence[int] = ()) -> Path:
    """Render sequentially and resume only checksum-verified finished results."""
    root = folder.resolve(strict=True)
    manifest = verify_job(root)
    if product_keyframes is None and (root / "product-keyframes.json").is_file():
        product_keyframes = root / "product-keyframes.json"
    scene_mode = manifest.get("scene_mode", "replacement")
    if scene_mode == "replacement" and retarget != "none":
        raise ValueError("ปรับสัดส่วนท่าทางใช้ได้เฉพาะโหมดเปลี่ยนฉาก")
    outputs = root / "renders"
    outputs.mkdir(exist_ok=True)
    total = len(manifest["characters"])
    first_bundle = root / manifest["characters"][0]["bundle"]
    source_frames = verify_local_bundle(first_bundle)["preflight"]["video"]["frame_count_estimate"]
    retry = set(retry_characters)
    if any(type(number) is not int or number < 1 or number > total for number in retry):
        raise ValueError("หมายเลขคาแรกเตอร์ที่ให้เรนเดอร์ใหม่ไม่ถูกต้อง")
    state_path = root / "run-report.json"
    state_path.write_text(json.dumps({"schema": "roilook-multichar-result-v1",
                                      "status": "rendering"}), encoding="utf-8")
    timings = []
    for index, item in enumerate(manifest["characters"], 1):
        destination = outputs / f"character-{index:02d}"
        final = destination / "roilook-fullbody.mp4"
        if index not in retry and _completed_render(final, scene_mode, retarget):
            record = json.loads((destination / "render-result.json").read_text(encoding="utf-8"))
            timings.append({"character": index, "render_seconds_this_run": 0,
                            "reused_verified_result": True, "seed": record.get("seed"),
                            "peak_used_memory_mb": record.get("gpu_metrics", {}).get("peak_used_memory_mb")})
            if progress:
                progress(index, total, f"คาแรกเตอร์ {index} เสร็จแล้ว")
            continue
        if progress:
            progress(index - 1, total, f"กำลังเรนเดอร์คาแรกเตอร์ {index}")
        started = time.perf_counter()
        seed = secrets.randbelow(2**31) if index in retry else 1000 + index
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "render-result.json").unlink(missing_ok=True)
        if scene_mode == "animation":
            run_wan_animation(root / item["bundle"], wan_repo, model_dir,
                              process_models, destination, python_executable, retarget, seed)
        else:
            run_wan_replacement(root / item["bundle"], wan_repo, model_dir,
                                process_models, destination, python_executable, seed)
        if not _completed_render(final, scene_mode, retarget):
            raise RuntimeError(f"ตรวจผลคาแรกเตอร์ {index} ไม่ผ่าน")
        elapsed = time.perf_counter() - started
        record = json.loads((destination / "render-result.json").read_text(encoding="utf-8"))
        timings.append({"character": index,
                        "render_seconds_this_run": round(elapsed, 2),
                        "effective_source_frames_per_second": round(source_frames / elapsed, 2),
                        "peak_used_memory_mb": record.get("gpu_metrics", {}).get("peak_used_memory_mb"),
                        "reused_verified_result": False, "seed": seed})
        if progress:
            progress(index, total, f"คาแรกเตอร์ {index} เสร็จแล้ว")
    source = _source_in_job(root, manifest)
    videos = [outputs / f"character-{i:02d}" / "roilook-fullbody.mp4"
              for i in range(1, total + 1)]
    if product_keyframes is not None:
        keyframes = json.loads(product_keyframes.read_text(encoding="utf-8"))
        protected = []
        for index, video in enumerate(videos, 1):
            if progress:
                progress(index - 1, total, f"รักษาภาพสินค้าคาแรกเตอร์ {index}")
            target = video.parent / "product-protected.mp4"
            protect_product(source, video, keyframes, target)
            protected.append(target)
        videos = protected
    assembled = compose_comparison(source, videos, root / "comparison.mp4")
    report = {
        "schema": "roilook-multichar-result-v1",
        "status": "completed_needs_visual_review",
        "backend": f"wan2.2-animate-14b-{scene_mode}",
        "retarget": retarget,
        "characters": total,
        "render_timings": timings,
        "product_overlay_used": product_keyframes is not None,
        "comparison": assembled.name,
        "comparison_sha256": _sha256(assembled),
        "review": ["ใบหน้าและผมต่อเนื่อง", "ปากตรงเสียง", "มือและนิ้ว",
                   "ซองสินค้าและตัวอักษร", "ขอบตัวและฉาก", "ภาพไม่กระพริบ"],
    }
    temporary = root / "run-report.partial.json"
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, root / "run-report.json")
    return assembled


class _TimedReader:
    def __init__(self, path: Path):
        self.capture = cv2.VideoCapture(str(path))
        if not self.capture.isOpened():
            raise ValueError(f"เปิดวิดีโอไม่ได้: {path}")
        self.fps = float(self.capture.get(cv2.CAP_PROP_FPS))
        self.count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if self.fps <= 0 or self.count < 1 or min(self.width, self.height) < 64:
            self.close()
            raise ValueError(f"ข้อมูลวิดีโอไม่ถูกต้อง: {path}")
        self.index = -1
        self.frame = None

    @property
    def duration(self) -> float:
        return self.count / self.fps

    def at(self, seconds: float) -> np.ndarray:
        target = min(self.count - 1, max(0, round(seconds * self.fps)))
        while self.index < target:
            ok, frame = self.capture.read()
            if not ok:
                raise ValueError("อ่านเฟรมวิดีโอไม่ครบ")
            self.frame = frame
            self.index += 1
        return self.frame

    def close(self) -> None:
        self.capture.release()


def _fit(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    canvas = np.full((height, width, 3), 24, dtype=np.uint8)
    scale = min(width / frame.shape[1], height / frame.shape[0])
    resized = cv2.resize(frame, (max(1, round(frame.shape[1] * scale)),
                                 max(1, round(frame.shape[0] * scale))),
                         interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    left = (width - resized.shape[1]) // 2
    top = (height - resized.shape[0]) // 2
    canvas[top:top + resized.shape[0], left:left + resized.shape[1]] = resized
    return canvas


def _label(frame: np.ndarray, label: str) -> None:
    cv2.rectangle(frame, (0, 0), (min(frame.shape[1], 24 + 15 * len(label)), 34),
                  (30, 30, 30), -1)
    cv2.putText(frame, label, (10, 24), cv2.FONT_HERSHEY_SIMPLEX,
                .65, (255, 255, 255), 2, cv2.LINE_AA)


def protect_product(source: Path, generated: Path, keyframes: list[dict],
                    output: Path, feather: int = 8) -> Path:
    """Overlay a manually tracked source rectangle; keep raw render untouched.

    Boxes are in source-video pixels. This is a review aid, not automatic object
    segmentation, and works only when subject/product positions still align.
    """
    source = source.resolve(strict=True)
    generated = generated.resolve(strict=True)
    output = output.resolve()
    if output in {source, generated}:
        raise ValueError("ไฟล์รักษาภาพสินค้าต้องแยกจากต้นฉบับและผลเรนเดอร์")
    if not verify_video(source) or not verify_video(generated):
        raise ValueError("คลิปต้นฉบับหรือผลเรนเดอร์ถอดรหัสไม่ครบ")
    original = _TimedReader(source)
    rendered = _TimedReader(generated)
    try:
        if abs(original.duration - rendered.duration) > min(.5, 2 / original.fps):
            raise ValueError("ความยาวผลเรนเดอร์ไม่ตรงกับต้นฉบับ")
        if abs(original.width / original.height - rendered.width / rendered.height) > .02:
            raise ValueError("สัดส่วนผลเรนเดอร์ต่างจากต้นฉบับเกินกว่าจะวางสินค้าได้")
        if not isinstance(keyframes, list) or not keyframes:
            raise ValueError("ต้องระบุกรอบสินค้าอย่างน้อยหนึ่งตำแหน่ง")
        points = []
        for item in keyframes:
            if not isinstance(item, dict) or "second" not in item or not ({"box", "polygon"} & item.keys()):
                raise ValueError("ข้อมูลสินค้าต้องมี second และ box หรือ polygon")
            second = float(item["second"])
            if "polygon" in item:
                polygon = [[float(coordinate) for coordinate in vertex]
                           for vertex in item["polygon"]]
            else:
                x, y, w, h = [float(value) for value in item["box"]]
                if w <= 0 or h <= 0:
                    raise ValueError("กรอบสินค้าต้องกว้างและสูงกว่า 0")
                polygon = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
            if (not math.isfinite(second) or second < 0 or second > original.duration or
                    not 3 <= len(polygon) <= 24 or
                    any(len(vertex) != 2 or not all(math.isfinite(v) for v in vertex) or
                        not 0 <= vertex[0] < original.width or
                        not 0 <= vertex[1] < original.height for vertex in polygon)):
                raise ValueError("รูปหลายเหลี่ยมสินค้าอยู่นอกภาพหรือเวลาไม่ถูกต้อง")
            points.append((second, polygon))
        if any(points[i][0] >= points[i + 1][0] for i in range(len(points) - 1)):
            raise ValueError("เวลา keyframe ของสินค้าต้องเรียงจากน้อยไปมาก")
        if len({len(polygon) for _second, polygon in points}) != 1:
            raise ValueError("ทุก keyframe ต้องมีจำนวนจุด polygon เท่ากัน")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".roilook-product-", dir=output.parent) as temp:
            silent = Path(temp) / "protected-silent.mp4"
            partial = Path(temp) / "protected-audio.mp4"
            writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"),
                                     rendered.fps, (rendered.width, rendered.height))
            if not writer.isOpened():
                raise RuntimeError("เริ่มเข้ารหัสผลรักษาภาพสินค้าไม่ได้")
            try:
                segment = 0
                for index in range(rendered.count):
                    second = index / rendered.fps
                    while segment + 1 < len(points) - 1 and second > points[segment + 1][0]:
                        segment += 1
                    if second <= points[0][0]:
                        polygon = points[0][1]
                    elif second >= points[-1][0]:
                        polygon = points[-1][1]
                    else:
                        first, last = points[segment], points[segment + 1]
                        fraction = (second - first[0]) / (last[0] - first[0])
                        polygon = [[a + (b - a) * fraction for a, b in zip(start, end)]
                                   for start, end in zip(first[1], last[1])]
                    sx = rendered.width / original.width
                    sy = rendered.height / original.height
                    mask = np.zeros((rendered.height, rendered.width), dtype=np.float32)
                    vertices = np.array([[round(x * sx), round(y * sy)]
                                         for x, y in polygon], dtype=np.int32)
                    cv2.fillPoly(mask, [vertices], 1)
                    if feather:
                        mask = cv2.GaussianBlur(mask, (0, 0), feather)
                    source_frame = cv2.resize(original.at(second),
                                              (rendered.width, rendered.height))
                    generated_frame = rendered.at(second)
                    alpha = mask[:, :, None]
                    merged = np.clip(source_frame * alpha + generated_frame * (1 - alpha),
                                     0, 255).astype(np.uint8)
                    writer.write(merged)
            finally:
                writer.release()
            result = subprocess.run([
                ffmpeg_path(), "-y", "-v", "error", "-i", str(silent),
                "-i", str(source), "-map", "0:v:0", "-map", "1:a:0?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
                "-t", str(rendered.duration), str(partial),
            ], capture_output=True, text=True,
                timeout=max(60, round(rendered.duration * 8)))
            if result.returncode or not verify_video(partial):
                raise RuntimeError("ผสานเสียงผลรักษาภาพสินค้าไม่สำเร็จ: " + result.stderr[-300:])
            os.replace(partial, output)
    finally:
        original.close()
        rendered.close()
    return output


def compose_comparison(source: Path, videos: Sequence[Path], output: Path,
                       width: int = 1440, height: int = 810,
                       progress: Progress | None = None) -> Path:
    """Create a 1+8 review grid with original audio and time-aligned frames."""
    if not 1 <= len(videos) <= 8:
        raise ValueError("ต้องมีวิดีโอผลลัพธ์ 1–8 ไฟล์")
    if width < 640 or height < 360 or width % 10 or height % 2:
        raise ValueError("ขนาดตารางวิดีโอไม่ถูกต้อง")
    source = source.resolve(strict=True)
    outputs = [p.resolve(strict=True) for p in videos]
    output = output.resolve()
    if output in {source, *outputs}:
        raise ValueError("ไฟล์ตารางต้องแยกจากไฟล์วิดีโอต้นทาง")
    if any(not verify_video(path) for path in [source, *outputs]):
        raise ValueError("มีไฟล์วิดีโอที่ถอดรหัสไม่ครบ")
    readers: list[_TimedReader] = []
    try:
        for path in [source, *outputs]:
            readers.append(_TimedReader(path))
        original = readers[0]
        tolerance = min(.5, 2 / original.fps)
        if any(abs(reader.duration - original.duration) > tolerance for reader in readers[1:]):
            raise ValueError("ความยาวคลิปตัวละครไม่ตรงกับต้นฉบับ")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".roilook-grid-", dir=output.parent) as temp:
            silent = Path(temp) / "grid-silent.mp4"
            partial = Path(temp) / "grid-with-audio.mp4"
            writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"),
                                     original.fps, (width, height))
            if not writer.isOpened():
                raise RuntimeError("เริ่มสร้างตารางวิดีโอไม่ได้")
            try:
                left_width = width // 3
                tile_width = (width - left_width) // 4
                tile_height = height // 2
                for frame_index in range(original.count):
                    second = frame_index / original.fps
                    canvas = np.full((height, width, 3), 16, dtype=np.uint8)
                    left = _fit(original.at(second), left_width, height)
                    _label(left, "Original")
                    canvas[:, :left_width] = left
                    for index, reader in enumerate(readers[1:]):
                        tile = _fit(reader.at(second), tile_width, tile_height)
                        _label(tile, f"Character {index + 1}")
                        x = left_width + (index % 4) * tile_width
                        y = (index // 4) * tile_height
                        canvas[y:y + tile_height, x:x + tile_width] = tile
                    writer.write(canvas)
                    if progress and (frame_index % max(1, math.ceil(original.fps)) == 0 or
                                     frame_index == original.count - 1):
                        progress(frame_index + 1, original.count, "กำลังสร้างวิดีโอเปรียบเทียบ")
            finally:
                writer.release()
            result = subprocess.run([
                ffmpeg_path(), "-y", "-v", "error", "-i", str(silent),
                "-i", str(source), "-map", "0:v:0", "-map", "1:a:0?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
                "-t", str(original.duration), str(partial),
            ], capture_output=True, text=True,
                timeout=max(60, round(original.duration * 8)))
            if result.returncode or not verify_video(partial):
                raise RuntimeError("สร้างหรือผสานเสียงวิดีโอเปรียบเทียบไม่สำเร็จ: " + result.stderr[-300:])
            os.replace(partial, output)
    finally:
        for reader in readers:
            reader.close()
    return output
