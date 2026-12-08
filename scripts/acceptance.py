"""Local software acceptance on generated synthetic media only."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import cv2

from roilook.batch import create_manifest, run_manifest
from roilook.media import ffmpeg_path, verify_video


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    source = root / "assets/demo/source-with-audio.mp4"
    characters = [root / f"assets/demo/portrait-{i}.png" for i in range(2, 7)]
    with tempfile.TemporaryDirectory(prefix="roilook-acceptance-") as directory:
        temp = Path(directory)
        manifest = temp / "jobs.json"
        create_manifest(source, characters, temp / "outputs", manifest)
        data = run_manifest(manifest, root / ".roilook/models")
        assert all(job["status"] == "completed" for job in data["jobs"]), data
        assert all(verify_video(Path(job["output"])) for job in data["jobs"])
        capture = cv2.VideoCapture(str(source))
        source_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        capture.release()
        for job in data["jobs"]:
            path = Path(job["output"])
            video = cv2.VideoCapture(str(path))
            assert int(video.get(cv2.CAP_PROP_FRAME_COUNT)) == source_frames
            video.release()
            info = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
            assert "Video: h264" in info.stderr and "Audio: aac" in info.stderr, info.stderr
        live = temp / "live"
        live.mkdir()
        control = live / "control.json"
        control.write_text(json.dumps({"action": "run"}), encoding="utf-8")
        command = [sys.executable, "-m", "roilook.live_worker", "--source", str(source), "--character", str(characters[0]), "--output-dir", str(live), "--model-cache", str(root / ".roilook/models"), "--control", str(control)]
        process = subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 15
            status = None
            while time.monotonic() < deadline:
                try:
                    status = json.loads((live / "status.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    time.sleep(0.1)
                    continue
                if status["state"] == "ready":
                    break
                time.sleep(0.1)
            assert status and status["state"] == "ready", status
            control.write_text(json.dumps({"action": "pause"}), encoding="utf-8")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    status = json.loads((live / "status.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    time.sleep(0.1)
                    continue
                if status["state"] == "paused":
                    break
                time.sleep(0.1)
            assert status["state"] == "paused", status
        finally:
            control.write_text(json.dumps({"action": "stop"}), encoding="utf-8")
            out, err = process.communicate(timeout=10)
            assert process.returncode == 0, err
        print(json.dumps({"batch_outputs": 5, "frames_each": source_frames, "video": "h264", "audio": "aac", "live_state": "ready/paused/stopped", "environment": "synthetic file source, CPU"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
