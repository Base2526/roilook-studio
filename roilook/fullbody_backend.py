"""Portable Wan-Animate command plan and verified output publication.

The planning and audio stages are CPU-testable. Actual model inference needs
external Wan code, its separately licensed preprocessing weights, and a GPU.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading

import cv2

from .fullbody import _sha256, verify_local_bundle
from .media import ffmpeg_path, verify_video


@dataclass(frozen=True)
class Stage:
    name: str
    argv: tuple[str, ...]
    cwd: Path


def check_wan_gpu(python_executable: str) -> dict:
    """Probe the Python environment that will actually execute Wan."""
    code = (
        "import json,torch;"
        "print(json.dumps({'cuda':torch.cuda.is_available(),"
        "'devices':[{'name':torch.cuda.get_device_name(i),"
        "'total_memory_gb':round(torch.cuda.get_device_properties(i).total_memory/1024**3,2)}"
        " for i in range(torch.cuda.device_count())]}))"
    )
    try:
        result = subprocess.run([python_executable, "-c", code],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("เรียก Python ของ Wan เพื่อตรวจ GPU ไม่ได้") from exc
    if result.returncode:
        raise RuntimeError("Python ของ Wan ยังใช้ PyTorch/CUDA ไม่ได้: " + result.stderr[-300:])
    try:
        data = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError("ผลตรวจ GPU จาก Python ของ Wan ไม่ถูกต้อง") from exc
    if not data.get("cuda") or not data.get("devices"):
        raise RuntimeError("Python ของ Wan ไม่พบ CUDA GPU ที่ใช้ได้")
    return data


def plan_wan_replacement(bundle: Path, wan_repo: Path, model_dir: Path,
                         process_models: Path, output_dir: Path,
                         python_executable: str,
                         seed: int | None = None) -> tuple[list[Stage], Path, Path]:
    return _plan_wan(bundle, wan_repo, model_dir, process_models, output_dir,
                     python_executable, "replacement", "none", seed)


def plan_wan_animation(bundle: Path, wan_repo: Path, model_dir: Path,
                       process_models: Path, output_dir: Path,
                       python_executable: str,
                       retarget: str = "none",
                       seed: int | None = None) -> tuple[list[Stage], Path, Path]:
    """Animate the reference person and scene using the source performance."""
    return _plan_wan(bundle, wan_repo, model_dir, process_models, output_dir,
                     python_executable, "animation", retarget, seed)


def _plan_wan(bundle: Path, wan_repo: Path, model_dir: Path,
              process_models: Path, output_dir: Path, python_executable: str,
              scene_mode: str, retarget: str,
              seed: int | None = None) -> tuple[list[Stage], Path, Path]:
    if scene_mode not in {"animation", "replacement"}:
        raise ValueError("โหมดฉาก Wan ไม่ถูกต้อง")
    if retarget not in {"none", "basic", "enhanced"} or (scene_mode == "replacement" and retarget != "none"):
        raise ValueError("โหมดปรับสัดส่วนท่าทางไม่ถูกต้อง")
    if seed is not None and not 0 <= seed < 2**31:
        raise ValueError("seed ต้องอยู่ระหว่าง 0 ถึง 2147483647")
    manifest = verify_local_bundle(bundle)
    root = bundle.resolve(strict=True)
    repo = wan_repo.resolve(strict=True)
    model = model_dir.resolve(strict=True)
    process = process_models.resolve(strict=True)
    preprocess_script = repo / "wan" / "modules" / "animate" / "preprocess" / "preprocess_data.py"
    generate_script = repo / "generate.py"
    required = [preprocess_script, generate_script,
                process / "det" / "yolov10m.onnx",
                process / "pose2d" / "vitpose_h_wholebody.onnx"]
    if scene_mode == "replacement":
        required.append(process / "sam2" / "sam2_hiera_large.pt")
    if retarget == "enhanced":
        required.append(process / "FLUX.1-Kontext-dev")
    for path in required:
        if path.name == "FLUX.1-Kontext-dev" and path.is_dir() and any(path.iterdir()):
            continue
        if not path.is_file():
            raise FileNotFoundError(f"ขาดไฟล์ที่ Wan-Animate ต้องใช้: {path.name}")
    if not any(model.iterdir()):
        raise ValueError("โฟลเดอร์น้ำหนัก Wan-Animate ว่าง")
    source = root / manifest["inputs"]["source"]["file"]
    character = root / manifest["inputs"]["character"]["file"]
    output = output_dir.resolve()
    preprocessed = output / "preprocessed"
    silent = output / "generated-silent.mp4"
    preprocess_args = [python_executable, str(preprocess_script),
                       "--ckpt_path", str(process), "--video_path", str(source),
                       "--refer_path", str(character), "--save_path", str(preprocessed),
                       "--resolution_area", "1280", "720"]
    generate_args = [python_executable, str(generate_script), "--task", "animate-14B",
                     "--ckpt_dir", str(model), "--src_root_path", str(preprocessed),
                     "--refert_num", "1"]
    if scene_mode == "replacement":
        preprocess_args.extend(("--iterations", "3", "--k", "7", "--w_len", "1",
                                "--h_len", "1", "--replace_flag"))
        generate_args.extend(("--replace_flag", "--use_relighting_lora"))
    elif retarget != "none":
        preprocess_args.append("--retarget_flag")
        if retarget == "enhanced":
            preprocess_args.append("--use_flux")
    if seed is not None:
        generate_args.extend(("--base_seed", str(seed)))
    generate_args.extend(("--save_file", str(silent)))
    stages = [Stage("preprocess", tuple(preprocess_args), repo),
              Stage("generate", tuple(generate_args), repo)]
    return stages, source, silent


def _video_info(path: Path) -> tuple[float, float]:
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("เปิดวิดีโอเพื่อตรวจความยาวไม่ได้")
        fps = capture.get(cv2.CAP_PROP_FPS)
        frames = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if fps <= 0 or frames <= 0:
            raise ValueError("วิดีโอไม่มี FPS หรือเฟรมที่ถูกต้อง")
        return frames / fps, fps
    finally:
        capture.release()


def _gpu_sample() -> tuple[int, int] | None:
    executable = shutil.which("nvidia-smi")
    if not executable:
        return None
    try:
        result = subprocess.run([
            executable, "--query-gpu=memory.used,utilization.gpu",
            "--format=csv,noheader,nounits",
        ], capture_output=True, text=True, timeout=3)
        if result.returncode:
            return None
        values = []
        for line in result.stdout.splitlines():
            memory, utilization = (part.strip() for part in line.split(",", 1))
            values.append((int(memory), int(utilization)))
        return (max(item[0] for item in values),
                max(item[1] for item in values)) if values else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def publish_rendered_video(silent_video: Path, original_video: Path, output: Path) -> Path:
    """Attach original audio only after duration and full decode checks pass."""
    silent_video = silent_video.resolve(strict=True)
    original_video = original_video.resolve(strict=True)
    output = output.resolve()
    if output in {silent_video, original_video}:
        raise ValueError("ไฟล์ผลลัพธ์ต้องแยกจากไฟล์ต้นทาง")
    if not verify_video(silent_video):
        raise ValueError("วิดีโอที่เอนจินสร้างเปิดเล่นไม่ครบ")
    source_duration, source_fps = _video_info(original_video)
    silent_duration, _ = _video_info(silent_video)
    if abs(silent_duration - source_duration) > min(0.5, 2 / source_fps):
        raise ValueError("ความยาววิดีโอที่สร้างต่างจากต้นฉบับเกินสองเฟรม")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".partial" + output.suffix)
    try:
        result = subprocess.run([
            ffmpeg_path(), "-y", "-v", "error", "-i", str(silent_video),
            "-i", str(original_video), "-map", "0:v:0", "-map", "1:a:0?",
            "-c:v", "copy", "-c:a", "aac", "-t", str(silent_duration), str(temporary),
        ], capture_output=True, text=True, timeout=max(60, round(silent_duration * 4)))
        if result.returncode != 0 or not verify_video(temporary):
            raise RuntimeError("ผสานเสียงหรือถอดรหัสไฟล์ผลลัพธ์ไม่สำเร็จ")
        if abs(_video_info(temporary)[0] - source_duration) > min(0.5, 2 / source_fps):
            raise RuntimeError("ไฟล์หลังผสานเสียงมีความยาวไม่ตรงต้นฉบับ")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


def run_wan_replacement(bundle: Path, wan_repo: Path, model_dir: Path,
                        process_models: Path, output_dir: Path,
                        python_executable: str,
                        seed: int | None = None) -> Path:
    """Run external code only when explicitly called on a provisioned GPU host."""
    return _run_wan(bundle, wan_repo, model_dir, process_models, output_dir,
                    python_executable, "replacement", "none", seed)


def run_wan_animation(bundle: Path, wan_repo: Path, model_dir: Path,
                      process_models: Path, output_dir: Path,
                      python_executable: str, retarget: str = "none",
                      seed: int | None = None) -> Path:
    return _run_wan(bundle, wan_repo, model_dir, process_models, output_dir,
                    python_executable, "animation", retarget, seed)


def _run_wan(bundle: Path, wan_repo: Path, model_dir: Path,
             process_models: Path, output_dir: Path,
             python_executable: str, scene_mode: str, retarget: str,
             seed: int | None) -> Path:
    stages, source, silent = _plan_wan(
        bundle, wan_repo, model_dir, process_models, output_dir,
        python_executable, scene_mode, retarget, seed)
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    preprocessed = output_dir / "preprocessed"
    if preprocessed.exists():
        if (preprocessed.is_symlink() or not preprocessed.is_dir() or
                preprocessed.resolve(strict=True) != output_dir / "preprocessed"):
            raise ValueError("โฟลเดอร์ข้อมูล Wan เก่าไม่ปลอดภัยสำหรับการสร้างใหม่")
        shutil.rmtree(preprocessed)
    silent.unlink(missing_ok=True)
    stop_monitor = threading.Event()
    samples: list[tuple[int, int]] = []

    def monitor_gpu() -> None:
        while not stop_monitor.is_set():
            sample = _gpu_sample()
            if sample is not None:
                samples.append(sample)
            if stop_monitor.wait(2):
                break

    monitor = threading.Thread(target=monitor_gpu, daemon=True)
    monitor.start()
    try:
        for stage in stages:
            log_path = output_dir / f"{stage.name}.log"
            with log_path.open("wb") as log:
                result = subprocess.run(stage.argv, cwd=stage.cwd,
                                        stdout=log, stderr=subprocess.STDOUT)
            if result.returncode != 0:
                raise RuntimeError(
                    f"Wan-Animate ขั้น {stage.name} ล้มเหลว (exit {result.returncode}); "
                    f"ดูรายละเอียดใน {log_path}")
    finally:
        stop_monitor.set()
        monitor.join(timeout=4)
        metrics = {
            "schema": "roilook-gpu-metrics-v1",
            "samples": len(samples),
            "peak_used_memory_mb": max((item[0] for item in samples), default=None),
            "peak_gpu_utilization_percent": max((item[1] for item in samples), default=None),
        }
        (output_dir / "gpu-metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    final = publish_rendered_video(silent, source, output_dir / "roilook-fullbody.mp4")
    digest = _sha256(final)
    result_path = output_dir / "render-result.json"
    result_path.write_text(json.dumps({
        "schema": "roilook-fullbody-render-v1", "status": "completed",
        "output": final.name, "sha256": digest,
        "backend": f"wan2.2-animate-14b-{scene_mode}",
        "retarget": retarget,
        "seed": seed,
        "gpu_metrics": metrics,
    }, indent=2), encoding="utf-8")
    return final
