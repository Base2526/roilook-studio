"""Explicit Wan-Animate handoff runner. Planning never starts inference."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .fullbody_backend import plan_wan_replacement, run_wan_replacement


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare or execute a local Wan-Animate replacement job")
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--wan-repo", required=True, type=Path)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--preprocess-models", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--execute", action="store_true", help="Actually run external Wan code on a provisioned GPU host")
    args = parser.parse_args()
    try:
        stages, _, _ = plan_wan_replacement(
            args.bundle, args.wan_repo, args.model_dir,
            args.preprocess_models, args.output_dir, args.python)
        if args.execute:
            output = run_wan_replacement(
                args.bundle, args.wan_repo, args.model_dir,
                args.preprocess_models, args.output_dir, args.python)
            print(json.dumps({"status": "completed", "output": str(output)}, ensure_ascii=False))
        else:
            print(json.dumps({"status": "planned_only", "uploaded": False,
                              "stages": [{"name": stage.name, "argv": list(stage.argv),
                                          "cwd": str(stage.cwd)} for stage in stages]}, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
