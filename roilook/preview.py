"""Render a single comparison frame outside the UI process."""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np

from .engine import FaceLandmarker, create_engine, ensure_landmarker_model


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--character", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model-cache", type=Path, required=True)
    args = parser.parse_args()
    capture = cv2.VideoCapture(str(args.input))
    try:
        ok, frame = capture.read()
        if not ok:
            raise ValueError("อ่านเฟรมแรกของคลิปไม่ได้")
    finally:
        capture.release()
    landmarker = FaceLandmarker(ensure_landmarker_model(args.model_cache))
    try:
        after = create_engine("mediapipe-geometric-v1", args.character, landmarker).swap(frame)
    finally:
        landmarker.close()
    comparison = np.hstack((frame, after))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(args.output), comparison):
        raise RuntimeError("บันทึกภาพพรีวิวไม่ได้")
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
