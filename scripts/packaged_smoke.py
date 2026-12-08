"""Verify the frozen Windows app runs UI, preview and batch workers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from roilook.media import verify_video


def call(exe: Path, *args: str, env: dict | None = None) -> None:
    result = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=45, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"{args[0]} failed: {result.returncode}\n{result.stdout[-1000:]}\n{result.stderr[-1000:]}")


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    exe = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / "dist/RoiLookStudio/RoiLookStudio.exe"
    if not exe.is_file():
        raise FileNotFoundError(exe)
    with tempfile.TemporaryDirectory(prefix="roilook-frozen-") as directory:
        temp = Path(directory)
        env = dict(os.environ)
        env["LOCALAPPDATA"] = str(temp)
        model_cache = root / ".roilook/models"
        call(exe, "--health-check", env=env)
        manifest_path = temp / "RoiLook Studio/characters.json"
        seeded = json.loads(manifest_path.read_text(encoding="utf-8"))["characters"]
        if len(seeded) != 5:
            raise AssertionError("installed UI did not seed five examples")
        call(exe, "--health-check", env=env)
        if [item["id"] for item in json.loads(manifest_path.read_text(encoding="utf-8"))["characters"]] != [item["id"] for item in seeded]:
            raise AssertionError("second launch duplicated demo characters")
        preview = temp / "preview.png"
        call(exe, "--preview-worker", "--input", str(root / "assets/demo/source-with-audio.mp4"), "--character", str(root / "assets/demo/portrait-2.png"), "--output", str(preview), "--model-cache", str(model_cache), env=env)
        if not preview.is_file():
            raise AssertionError("packaged preview missing")
        manifest = temp / "jobs.json"
        call(exe, "--batch-worker", "--input", str(root / "assets/demo/source-with-audio.mp4"), "--character", str(root / "assets/demo/portrait-2.png"), "--output-dir", str(temp / "outputs"), "--manifest", str(manifest), "--model-cache", str(model_cache), env=env)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        output = Path(data["jobs"][0]["output"])
        if data["jobs"][0]["status"] != "completed" or not verify_video(output):
            raise AssertionError(data["jobs"])
        live = temp / "live"
        live.mkdir()
        control = live / "control.json"
        control.write_text('{"action":"run"}', encoding="utf-8")
        process = subprocess.Popen([
            str(exe), "--live-worker", "--source", str(root / "assets/demo/source-with-audio.mp4"),
            "--character", str(root / "assets/demo/portrait-2.png"), "--output-dir", str(live),
            "--model-cache", str(model_cache), "--control", str(control),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                try:
                    state = json.loads((live / "status.json").read_text(encoding="utf-8"))
                    if state["state"] == "ready":
                        break
                except (OSError, ValueError, KeyError):
                    pass
                if process.poll() is not None:
                    raise AssertionError("packaged live worker exited early")
                time.sleep(0.1)
            else:
                raise AssertionError("packaged live worker did not become ready")
            control.write_text(json.dumps({"action": "run", "product": {"name": "สินค้า", "price": "199 บาท", "call_to_action": "สั่งซื้อเลย"}}, ensure_ascii=False), encoding="utf-8")
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    if json.loads((live / "status.json").read_text(encoding="utf-8")).get("product") == "สินค้า":
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(0.1)
            else:
                raise AssertionError("packaged product card was not applied")
            if not (live / "output-vertical.jpg").is_file() or not (live / "output-horizontal.jpg").is_file():
                raise AssertionError("packaged product card output missing")
            control.write_text('{"action":"pause"}', encoding="utf-8")
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    if json.loads((live / "status.json").read_text(encoding="utf-8"))["state"] == "paused":
                        break
                except (OSError, ValueError, KeyError):
                    pass
                time.sleep(0.1)
            else:
                raise AssertionError("packaged emergency slate did not activate")
        finally:
            control.write_text('{"action":"stop"}', encoding="utf-8")
            process.wait(timeout=15)
        if process.returncode != 0:
            raise AssertionError("packaged live worker failed on stop")
        print(json.dumps({"exe": str(exe), "ui": "ok", "demo_characters": len(seeded), "preview": "ok", "batch": "ok", "live": "ready-product-pause-stop", "output_bytes": output.stat().st_size}))


if __name__ == "__main__":
    main()
