"""Create a short synthetic test video with audio from the generated portrait."""

from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np

from roilook.media import ffmpeg_path


def main() -> None:
    source = Path("assets/demo/portrait-1.png")
    output = Path("assets/demo/source-with-audio.mp4")
    portrait = cv2.imread(str(source))
    if portrait is None:
        raise SystemExit(f"missing {source}")
    h, w = portrait.shape[:2]
    silent = output.with_name("source-silent.tmp.mp4")
    writer = cv2.VideoWriter(str(silent), cv2.VideoWriter_fourcc(*"mp4v"), 10, (w, h))
    if not writer.isOpened():
        raise SystemExit("could not create demo video")
    try:
        for frame_no in range(30):
            dx = 2.5 * np.sin(frame_no * 0.25)
            dy = 1.5 * np.cos(frame_no * 0.2)
            matrix = np.float32([[1, 0, dx], [0, 1, dy]])
            writer.write(cv2.warpAffine(portrait, matrix, (w, h), borderMode=cv2.BORDER_REFLECT_101))
    finally:
        writer.release()
    command = [ffmpeg_path(), "-y", "-v", "error", "-i", str(silent), "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-shortest", str(output)]
    try:
        subprocess.run(command, check=True)
    finally:
        silent.unlink(missing_ok=True)
    print(output)


if __name__ == "__main__":
    sys.exit(main())
