"""OBS -> local RTMP ingest -> independent channels -> playable MP4 tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import time

from roilook.channels import ChannelManager
from roilook.media import ffmpeg_path, verify_video
from roilook.obs import ObsClient


def wait_until(predicate, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.2)
    raise TimeoutError("local RTMP test timed out")


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    folder = root / "demo-output/channels"
    folder.mkdir(parents=True, exist_ok=True)
    config = json.loads(Path(os.environ["ROILOOK_OBS_TEST_CONFIG"]).read_text(encoding="utf-8"))
    source = "rtmp://127.0.0.1:1935/roilook"
    targets = [("ช่องทดสอบ A", "rtmp://127.0.0.1:1935/roilook-a"), ("ช่องทดสอบ B", "rtmp://127.0.0.1:1935/roilook-b"), ("ช่องเสีย", "rtmp://127.0.0.1:1999/unreachable")]
    with ObsClient(password=config["server_password"]) as obs:
        previous = obs.request("GetStreamServiceSettings")
        obs.request("SetStreamServiceSettings", {"streamServiceType": "rtmp_custom", "streamServiceSettings": {"server": source, "key": "", "use_auth": False}})
        try:
            obs.request("StartStream")
            wait_until(lambda: obs.request("GetStreamStatus")["outputBytes"] > 10000, 15)
            with ChannelManager(source, targets, retry_seconds=1) as manager:
                wait_until(lambda: all(item["status"] == "กำลังส่ง" for item in manager.poll()[:2]), 30)
                first_pid = manager.channels[0].process.pid
                manager.channels[1].process.terminate()
                manager.channels[1].process.wait(timeout=5)
                wait_until(lambda: manager.poll()[1]["attempts"] >= 2 and manager.channels[1].status == "กำลังส่ง", 30)
                assert manager.channels[0].process.pid == first_pid
                time.sleep(2)
                recordings = []
                for index, (_, url) in enumerate(targets[:2], start=1):
                    output = folder / f"channel-{index}.mp4"
                    result = subprocess.run([ffmpeg_path(), "-y", "-v", "error", "-i", url, "-t", "12", "-c", "copy", str(output)], capture_output=True, text=True, timeout=35)
                    if result.returncode != 0 or not verify_video(output):
                        raise AssertionError(f"channel {index} did not produce playable output: {result.stderr[-300:]} statuses={manager.poll()}")
                    recordings.append(output.stat().st_size)
                statuses = manager.poll()
                assert statuses[2]["status"] != "กำลังส่ง", statuses
                print(json.dumps({"valid_channels": 2, "files_bytes": recordings, "failure_isolated": True, "recovered_channel_attempts": manager.channels[1].attempts, "bad_channel": statuses[2]["status"], "obs_stream_bytes": obs.request("GetStreamStatus")["outputBytes"]}, ensure_ascii=True))
        finally:
            if obs.request("GetStreamStatus")["outputActive"]:
                obs.request("StopStream")
            wait_until(lambda: not obs.request("GetStreamStatus")["outputActive"], 10)
            obs.request("SetStreamServiceSettings", previous)


if __name__ == "__main__":
    main()
