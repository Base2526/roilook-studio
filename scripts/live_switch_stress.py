"""Synthetic live character switching stability check."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="roilook-live-switch-") as directory:
        live = Path(directory)
        control = live / "control.json"
        control.write_text('{"action":"run"}', encoding="utf-8")
        command = [sys.executable, "-m", "roilook.live_worker", "--source", str(root / "assets/demo/source-with-audio.mp4"), "--character", str(root / "assets/demo/portrait-2.png"), "--output-dir", str(live), "--model-cache", str(root / ".roilook/models"), "--control", str(control)]
        process = subprocess.Popen(command, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    if json.loads((live / "status.json").read_text(encoding="utf-8"))["state"] == "ready":
                        break
                except (OSError, ValueError, KeyError):
                    pass
                time.sleep(0.1)
            else:
                raise AssertionError("live worker did not become ready")
            ready_after_switch = 0
            for i in range(10):
                character = root / f"assets/demo/portrait-{i + 2}.png"
                try:
                    previous_sequence = json.loads((live / "status.json").read_text(encoding="utf-8"))["sequence"]
                except (OSError, ValueError, KeyError):
                    previous_sequence = -1
                control.write_text(json.dumps({"action": "run", "character": str(character)}), encoding="utf-8")
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise AssertionError("live worker crashed while switching")
                    try:
                        state = json.loads((live / "status.json").read_text(encoding="utf-8"))
                        if state["state"] == "ready" and state["sequence"] > previous_sequence:
                            ready_after_switch += 1
                            break
                    except (OSError, ValueError, KeyError):
                        pass
                    time.sleep(0.1)
                else:
                    raise AssertionError(f"live worker not ready after switch {i + 1}")
            print(json.dumps({"switch_requests": 10, "ready_after_switch": ready_after_switch, "worker_crash": False}))
        finally:
            control.write_text('{"action":"stop"}', encoding="utf-8")
            _, error = process.communicate(timeout=15)
            if process.returncode != 0:
                raise AssertionError(error[-1000:])


if __name__ == "__main__":
    main()
