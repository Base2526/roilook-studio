"""Prepare, render, resume, and assemble offline character jobs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .multichar import compose_comparison, prepare_job, protect_product, render_job, verify_job
from .multichar_review import export_approved
from .fullbody_backend import check_wan_gpu


def _progress(done: int, total: int, message: str) -> None:
    print(json.dumps({"event": "progress", "done": done, "total": total,
                      "message": message}, ensure_ascii=True), flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RoiLook offline multi-character video")
    actions = parser.add_subparsers(dest="action", required=True)
    prepare = actions.add_parser("prepare", help="Validate and copy one source and 1–8 references")
    prepare.add_argument("--source", required=True, type=Path)
    prepare.add_argument("--character", required=True, action="append", type=Path)
    prepare.add_argument("--mode", choices=("upper_body", "full_body"), default="upper_body")
    prepare.add_argument("--scene-mode", choices=("animation", "replacement"),
                         default="animation", help="Use reference scene or preserve source scene")
    prepare.add_argument("--model-cache", type=Path, default=Path(".roilook/models"))
    prepare.add_argument("--destination", required=True, type=Path)
    check = actions.add_parser("verify", help="Verify portable job inputs")
    check.add_argument("--job", required=True, type=Path)
    render = actions.add_parser("render", help="Render or resume on a provisioned GPU host")
    render.add_argument("--job", required=True, type=Path)
    render.add_argument("--wan-repo", required=True, type=Path)
    render.add_argument("--model-dir", required=True, type=Path)
    render.add_argument("--preprocess-models", required=True, type=Path)
    render.add_argument("--python", default=sys.executable)
    render.add_argument("--retarget", choices=("none", "basic", "enhanced"),
                        default="none", help="Pose retargeting for animation mode")
    render.add_argument("--retry-character", type=int, action="append", default=[],
                        help="Force a new seed and rerender the selected character")
    render.add_argument("--product-keyframes", type=Path,
                        help="Optional JSON rectangles to restore the original product")
    gpu = actions.add_parser("gpu-check", help="Check the Wan Python environment and CUDA device")
    gpu.add_argument("--python", default=sys.executable)
    compare = actions.add_parser("compare", help="Build a review grid from completed videos")
    compare.add_argument("--source", required=True, type=Path)
    compare.add_argument("--video", required=True, action="append", type=Path)
    compare.add_argument("--output", required=True, type=Path)
    product = actions.add_parser("protect-product", help="Restore a manually tracked product area")
    product.add_argument("--source", required=True, type=Path)
    product.add_argument("--video", required=True, type=Path)
    product.add_argument("--keyframes", required=True, type=Path)
    product.add_argument("--output", required=True, type=Path)
    export = actions.add_parser("export", help="Export only a reviewed and approved grid")
    export.add_argument("--job", required=True, type=Path)
    export.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            path = prepare_job(args.source, args.character, args.mode, args.model_cache,
                               args.destination, _progress, args.scene_mode)
            manifest = verify_job(path)
            warnings = []
            for item in manifest["characters"]:
                child = json.loads((path / item["bundle"] / "manifest.json").read_text(encoding="utf-8"))
                warnings.extend(child["preflight"].get("warnings", []))
            result = {"status": "prepared", "job": str(path), "uploaded": False,
                      "warnings": list(dict.fromkeys(warnings))}
        elif args.action == "verify":
            manifest = verify_job(args.job)
            result = {"status": "verified", "job": str(args.job.resolve()),
                      "characters": len(manifest["characters"])}
        elif args.action == "gpu-check":
            result = {"status": "gpu_ready", "gpu": check_wan_gpu(args.python)}
        elif args.action == "render":
            gpu_info = check_wan_gpu(args.python)
            path = render_job(args.job, args.wan_repo, args.model_dir,
                              args.preprocess_models, args.python, _progress,
                              args.product_keyframes, args.retarget,
                              args.retry_character)
            result = {"status": "completed", "comparison": str(path), "gpu": gpu_info}
        elif args.action == "compare":
            path = compose_comparison(args.source, args.video, args.output,
                                      progress=_progress)
            result = {"status": "completed", "comparison": str(path)}
        elif args.action == "protect-product":
            keyframes = json.loads(args.keyframes.read_text(encoding="utf-8"))
            path = protect_product(args.source, args.video, keyframes, args.output)
            result = {"status": "completed", "output": str(path)}
        else:
            path = export_approved(args.job, args.output)
            result = {"status": "exported", "output": str(path)}
        print(json.dumps(result, ensure_ascii=True), flush=True)
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)},
                         ensure_ascii=True), file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
