"""Isolated preflight process, so a native model failure cannot close the UI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .fullbody import analyze_inputs, create_local_bundle


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", required=True, choices=("analyze", "bundle"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--character", type=Path, required=True)
    parser.add_argument("--mode", required=True, choices=("upper_body", "full_body"))
    parser.add_argument("--model-cache", type=Path, required=True)
    parser.add_argument("--result-dir", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    args.result_dir.mkdir(parents=True, exist_ok=True)
    try:
        if args.action == "analyze":
            report, preview = analyze_inputs(args.source, args.character, args.mode, args.model_cache)
            (args.result_dir / "preview.jpg").write_bytes(preview)
            result = {"action": "analyze", "report": report}
        else:
            folder = create_local_bundle(args.source, args.character, args.mode,
                                         args.model_cache, args.destination)
            result = {"action": "bundle", "folder": str(folder)}
        code = 0
    except Exception as exc:
        result = {"error": str(exc)}
        code = 1
    path = args.result_dir / "result.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
