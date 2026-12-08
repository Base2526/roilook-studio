"""Synthetic live worker -> OBS image input -> local recording acceptance."""

from __future__ import annotations

import json
import os
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import time

import cv2
from PIL import Image

from roilook.obs import ObsClient
from roilook.media import ffmpeg_path, verify_video


def wait_state(path: Path, expected: str, timeout: float = 15) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if state.get("state") == expected:
                return state
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    raise TimeoutError(f"worker did not reach {expected}")


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    config_path = Path(os.environ["ROILOOK_OBS_TEST_CONFIG"])
    password = json.loads(config_path.read_text(encoding="utf-8"))["server_password"]
    test_dir = root / "demo-output/live-obs-acceptance"
    test_dir.mkdir(parents=True, exist_ok=True)
    control = test_dir / "control.json"
    control.write_text(json.dumps({"action": "run"}), encoding="utf-8")
    command = [sys.executable, "-m", "roilook.live_worker", "--source", str(root / "assets/demo/source-with-audio.mp4"), "--character", str(root / "assets/demo/portrait-2.png"), "--output-dir", str(test_dir), "--model-cache", str(root / ".roilook/models"), "--control", str(control)]
    with (test_dir / "worker-stderr.log").open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen(command, cwd=root, stdout=subprocess.DEVNULL, stderr=stderr)
        try:
            ready = wait_state(test_dir / "status.json", "ready")
            time.sleep(1.5)
            samples = []
            for _ in range(15):
                try:
                    sample = json.loads((test_dir / "status.json").read_text(encoding="utf-8"))
                    if sample.get("state") == "ready" and sample.get("fps", 0) > 0:
                        samples.append(sample)
                except (OSError, ValueError):
                    pass
                time.sleep(0.1)
            if not samples:
                raise AssertionError("worker did not report warmed FPS")
            for name, dimensions in (("output-vertical.jpg", (540, 960)), ("output-horizontal.jpg", (960, 540))):
                with Image.open(test_dir / name) as image:
                    assert image.size == dimensions
            with ObsClient(password=password) as obs:
                obs.ensure_image_input("RoiLook Test 9x16", "RoiLook Vertical", test_dir / "output-vertical.jpg")
                obs.ensure_image_input("RoiLook Test 16x9", "RoiLook Horizontal", test_dir / "output-horizontal.jpg")
                obs.request("SetCurrentProgramScene", {"sceneName": "RoiLook Test 9x16"})
                before = obs.screenshot("RoiLook Vertical", 540, 960)
                assert len(before) > 1000
                control.write_text(json.dumps({"action": "run", "product": {"name": "สินค้าทดสอบ", "price": "199 บาท", "call_to_action": "สั่งซื้อเลย"}}, ensure_ascii=False), encoding="utf-8")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    try:
                        if json.loads((test_dir / "status.json").read_text(encoding="utf-8")).get("product") == "สินค้าทดสอบ":
                            break
                    except (OSError, ValueError):
                        pass
                    time.sleep(0.1)
                else:
                    raise AssertionError("product card did not reach live worker")
                (test_dir / "worker-product.jpg").write_bytes((test_dir / "output-vertical.jpg").read_bytes())
                deadline = time.monotonic() + 5
                card = before
                card_visible = False
                while not card_visible and time.monotonic() < deadline:
                    time.sleep(0.25)
                    card = obs.screenshot("RoiLook Vertical", 540, 960)
                    with Image.open(BytesIO(card)) as screenshot:
                        red, _green, blue = screenshot.convert("RGB").getpixel((50, 800))
                        card_visible = red < 100 and blue > red + 10
                assert card_visible, "OBS did not display product card"
                (test_dir / "obs-product.png").write_bytes(card)
                before = card
                recording = obs.record_seconds(3, test_dir / "recordings")
                assert verify_video(recording)
                details = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", str(recording)], capture_output=True, text=True).stderr
                assert "Video: h264" in details and "Audio: aac" in details
                control.write_text(json.dumps({"action": "pause"}), encoding="utf-8")
                wait_state(test_dir / "status.json", "paused")
                deadline = time.monotonic() + 5
                after = before
                while after == before and time.monotonic() < deadline:
                    time.sleep(0.3)
                    after = obs.screenshot("RoiLook Vertical", 540, 960)
                (test_dir / "obs-ready.png").write_bytes(before)
                (test_dir / "obs-paused.png").write_bytes(after)
                assert before != after, "OBS did not refresh to emergency slate"
            print(json.dumps({"obs_recording": str(recording), "bytes": recording.stat().st_size, "worker_fps_mean": round(sum(s["fps"] for s in samples) / len(samples), 1), "worker_latency_ms_mean": round(sum(s["latency_ms"] for s in samples) / len(samples)), "dropped_frames_max": max(s.get("dropped_frames", 0) for s in samples), "portrait": "540x960", "landscape": "960x540", "emergency": "seen in OBS", "audio": "AAC from OBS mic"}))
        finally:
            control.write_text(json.dumps({"action": "stop"}), encoding="utf-8")
            process.wait(timeout=10)
            assert process.returncode == 0


if __name__ == "__main__":
    main()
