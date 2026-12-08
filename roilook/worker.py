"""Command-line worker used by the app and by headless verification."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .batch import create_manifest, run_manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="RoiLook Studio batch worker")
    parser.add_argument("--input", type=Path, help="source MP4")
    parser.add_argument("--character", type=Path, action="append", default=[], help="source face portrait, repeatable")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--model-cache", type=Path, default=Path.home() / ".roilook-studio" / "models")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--control", type=Path)
    args = parser.parse_args()
    if not args.resume:
        if not args.input or not args.output_dir or not args.character:
            parser.error("--input, --output-dir and at least one --character are required")
        create_manifest(args.input, args.character, args.output_dir, args.manifest)
    # ASCII JSON keeps the QProcess pipe safe under Windows legacy code pages.
    result = run_manifest(args.manifest, args.model_cache, lambda event: print(json.dumps(event), flush=True), args.control)
    summary = {status: sum(job["status"] == status for job in result["jobs"]) for status in ("completed", "failed", "pending")}
    print(json.dumps({"type": "summary", **summary}), flush=True)
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
