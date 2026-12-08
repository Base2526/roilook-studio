"""Independent local RTMP relay processes for test destinations.

Public platform adapters and credential storage are intentionally separate work.
This module accepts loopback URLs only and never records URL values in logs.
"""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
from pathlib import Path
import subprocess
import threading
import time
from urllib.parse import urlsplit

from .media import ffmpeg_path


def _local_rtmp(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme != "rtmp" or not parts.hostname or not parts.path.strip("/") or parts.username or parts.password or parts.query:
        raise ValueError("ปลายทางทดสอบต้องเป็น RTMP ในเครื่องและไม่มีข้อมูลรับรอง")
    if parts.hostname != "localhost":
        try:
            if not ipaddress.ip_address(parts.hostname).is_loopback:
                raise ValueError("ปลายทางทดสอบต้องอยู่ในเครื่องนี้")
        except ValueError as exc:
            raise ValueError("ปลายทางทดสอบต้องอยู่ในเครื่องนี้") from exc


@dataclass
class Channel:
    name: str
    url: str
    process: subprocess.Popen | None = None
    status: str = "พร้อม"
    attempts: int = 0
    started_at: float = 0.0
    next_retry: float = 0.0
    last_exit_code: int | None = None
    bytes_sent: int = 0
    frames_sent: int = 0
    last_progress: float = 0.0


class ChannelManager:
    def __init__(self, source: str, destinations: list[tuple[str, str]], retry_seconds: float = 2.0):
        _local_rtmp(source)
        if len({url for _, url in destinations}) != len(destinations):
            raise ValueError("ปลายทางซ้ำ")
        for _, url in destinations:
            _local_rtmp(url)
        self.source = source
        self.channels = [Channel(name, url) for name, url in destinations]
        self.retry_seconds = retry_seconds
        self.running = False

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        for channel in self.channels:
            self._spawn(channel)

    def _spawn(self, channel: Channel) -> None:
        command = [
            ffmpeg_path(), "-nostdin", "-v", "error", "-stats_period", "0.5", "-progress", "pipe:1", "-i", self.source,
            "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-f", "flv", channel.url,
        ]
        reconnecting = channel.attempts > 0
        channel.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        channel.status = "กำลังเชื่อมใหม่" if reconnecting else "กำลังเชื่อม"
        channel.started_at = time.monotonic()
        channel.bytes_sent = 0
        channel.frames_sent = 0
        channel.last_progress = 0.0
        channel.attempts += 1
        threading.Thread(target=self._read_progress, args=(channel, channel.process), daemon=True).start()

    @staticmethod
    def _read_progress(channel: Channel, process: subprocess.Popen) -> None:
        if process.stdout is None:
            return
        for line in process.stdout:
            if line.startswith("frame="):
                try:
                    frames = int(line.partition("=")[2])
                except ValueError:
                    continue
                if channel.process is process:
                    channel.frames_sent = frames
            if line.startswith("total_size="):
                try:
                    size = int(line.partition("=")[2])
                except ValueError:
                    continue
                if size > 0 and channel.process is process:
                    channel.bytes_sent = size
                    channel.last_progress = time.monotonic()

    def poll(self) -> list[dict]:
        now = time.monotonic()
        for channel in self.channels:
            process = channel.process
            if process is not None:
                code = process.poll()
                if code is None:
                    if channel.bytes_sent > 0 and channel.frames_sent > 0:
                        channel.status = "กำลังส่ง"
                    if channel.last_progress and now - channel.last_progress > 15:
                        process.terminate()
                    continue
                channel.last_exit_code = code
                channel.process = None
                channel.status = "หลุด" if channel.status == "กำลังส่ง" else "ล้มเหลว"
                channel.next_retry = now + self.retry_seconds
            elif self.running and now >= channel.next_retry:
                self._spawn(channel)
        return [{"name": c.name, "status": c.status, "attempts": c.attempts, "bytes_sent": c.bytes_sent, "frames_sent": c.frames_sent, "exit_code": c.last_exit_code} for c in self.channels]

    def stop(self) -> None:
        self.running = False
        for channel in self.channels:
            process = channel.process
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
                channel.process = None
            channel.status = "พร้อม"

    def __enter__(self) -> "ChannelManager":
        self.start()
        return self

    def __exit__(self, *_args) -> None:
        self.stop()
