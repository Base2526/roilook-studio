"""Command-line entry for local whole-person input preflight and handoff."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .fullbody import analyze_inputs, create_local_bundle, verify_local_bundle
from .library import app_data_dir


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="ตรวจข้อมูลก่อนทดลองเปลี่ยนช่วงบน/ทั้งตัว (ยังไม่สร้างคลิป AI)")
    parser.add_argument("--video", type=Path)
    parser.add_argument("--character", type=Path)
    parser.add_argument("--mode", choices=("upper_body", "full_body"), default="upper_body")
    parser.add_argument("--model-cache", type=Path, default=app_data_dir() / "models")
    parser.add_argument("--bundle-dir", type=Path, help="สร้างชุดงานพร้อมสำเนาสื่อไว้ในโฟลเดอร์นี้")
    parser.add_argument("--verify-bundle", type=Path, help="ตรวจ SHA-256 ของชุดงานที่สร้างแล้ว")
    args = parser.parse_args()
    if args.verify_bundle:
        result = verify_local_bundle(args.verify_bundle)
        print(json.dumps({"valid": True, "schema": result["schema"], "status": result["status"]}))
        return 0
    if not args.video or not args.character:
        parser.error("ระบุ --video และ --character")
    if args.bundle_dir:
        folder = create_local_bundle(args.video, args.character, args.mode, args.model_cache, args.bundle_dir)
        print(json.dumps({"bundle": str(folder), "status": "awaiting_gpu_backend"}, ensure_ascii=False))
        return 0
    report, _preview = analyze_inputs(args.video, args.character, args.mode, args.model_cache)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["preflight_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
