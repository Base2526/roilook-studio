import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import cv2
import numpy as np

from roilook.fullbody import _arm_readiness, analyze_inputs, create_local_bundle, verify_local_bundle


MODEL_CACHE = Path(".roilook/models")
SOURCE = Path("assets/demo/fullbody-source.mp4")
CHARACTER = Path("assets/demo/fullbody-reference-2.png")


class FullBodyPreparationTests(unittest.TestCase):
    def test_upper_body_product_occlusion_is_warned_not_silently_accepted(self) -> None:
        samples = [{"arms": False, "elbows": False, "one_wrist": True}
                   for _ in range(12)]
        _arms, _elbows, one_wrist, errors, warnings = _arm_readiness(samples, 12, "upper_body")
        self.assertEqual(one_wrist, 12)
        self.assertFalse(errors)
        self.assertTrue(warnings)
        _arms, _elbows, _wrist, errors, _warnings = _arm_readiness(samples, 12, "full_body")
        self.assertTrue(errors)
        hidden = [{"arms": False, "elbows": False, "one_wrist": False}
                  for _ in range(12)]
        _arms, _elbows, _wrist, errors, _warnings = _arm_readiness(hidden, 12, "upper_body")
        self.assertTrue(errors)

    def test_preflight_detects_full_person_and_preview(self) -> None:
        report, preview = analyze_inputs(SOURCE, CHARACTER, "full_body", MODEL_CACHE, max_samples=4)
        self.assertEqual(report["sampled_frames"], 4)
        self.assertEqual(report["person_detected_frames"], 4)
        self.assertEqual(report["arms_visible_frames"], 4)
        self.assertEqual(report["legs_visible_frames"], 4)
        self.assertTrue(report["reference"]["arms"])
        self.assertTrue(report["preflight_passed"])
        self.assertEqual(report["render_status"], "not_run_requires_gpu_backend")
        self.assertNotIn(str(SOURCE.resolve()), json.dumps(report))
        self.assertIsNotNone(cv2.imdecode(np.frombuffer(preview, dtype=np.uint8), cv2.IMREAD_COLOR))

    def test_headshot_reference_is_rejected_for_full_body(self) -> None:
        report, _ = analyze_inputs(SOURCE, Path("assets/demo/portrait-2.png"), "full_body", MODEL_CACHE, max_samples=4)
        self.assertFalse(report["preflight_passed"])
        self.assertFalse(report["reference"]["legs"])

    def test_local_bundle_copies_inputs_and_checksums_without_render_claim(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = create_local_bundle(SOURCE, CHARACTER, "full_body", MODEL_CACHE, Path(directory))
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(verify_local_bundle(folder)["schema"], "roilook-fullbody-job-v1")
            self.assertEqual(manifest["status"], "awaiting_gpu_backend")
            self.assertFalse(manifest["uploaded"])
            self.assertEqual(manifest["preflight"]["render_status"], "not_run_requires_gpu_backend")
            for item in manifest["inputs"].values():
                copied = folder / item["file"]
                self.assertTrue(copied.is_file())
                self.assertEqual(hashlib.sha256(copied.read_bytes()).hexdigest(), item["sha256"])
            self.assertIsNotNone(cv2.imread(str(folder / "pose-preview.jpg")))
            self.assertFalse(list(Path(directory).glob(".roilook-preparing-*")))
            with (folder / manifest["inputs"]["character"]["file"]).open("ab") as stream:
                stream.write(b"tampered")
            with self.assertRaises(ValueError):
                verify_local_bundle(folder)

    def test_blank_source_cannot_create_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "blank.avi"
            writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"MJPG"), 5, (320, 320))
            for _ in range(5):
                writer.write(np.zeros((320, 320, 3), dtype=np.uint8))
            writer.release()
            report, _ = analyze_inputs(source, CHARACTER, "full_body", MODEL_CACHE, max_samples=2)
            self.assertFalse(report["preflight_passed"])
            with self.assertRaises(ValueError):
                create_local_bundle(source, CHARACTER, "full_body", MODEL_CACHE, Path(directory) / "jobs")
            self.assertFalse(list((Path(directory) / "jobs").glob("roilook-fullbody-*")) if (Path(directory) / "jobs").exists() else [])


if __name__ == "__main__":
    unittest.main()
