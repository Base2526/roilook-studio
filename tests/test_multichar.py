import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import cv2

from roilook.media import ffmpeg_path, verify_video
from roilook.multichar import compose_comparison, prepare_job, protect_product, render_job, verify_job


class MultiCharacterTests(unittest.TestCase):
    def test_prepare_two_references_and_detect_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = prepare_job(Path("assets/demo/fullbody-source.mp4"), [
                Path("assets/demo/fullbody-reference-1.png"),
                Path("assets/demo/fullbody-reference-2.png"),
            ], "full_body", Path(".roilook/models"), root)
            manifest = verify_job(job)
            self.assertEqual(len(manifest["characters"]), 2)
            self.assertEqual(manifest["scene_mode"], "animation")
            self.assertFalse(manifest["uploaded"])
            bundle = job / manifest["characters"][1]["bundle"]
            reference = next(bundle.glob("character.*"))
            with reference.open("ab") as stream:
                stream.write(b"changed")
            with self.assertRaises(ValueError):
                verify_job(job)

    def test_comparison_preserves_audio_and_rejects_wrong_duration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Path("assets/demo/source-with-audio.mp4").resolve()
            output = compose_comparison(source, [source, source], root / "comparison.mp4",
                                        width=640, height=360)
            self.assertTrue(verify_video(output))
            capture = cv2.VideoCapture(str(output))
            try:
                self.assertEqual((capture.get(cv2.CAP_PROP_FRAME_WIDTH),
                                  capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), (640, 360))
                self.assertEqual(int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), 30)
            finally:
                capture.release()
            audio = subprocess.run([ffmpeg_path(), "-v", "error", "-i", str(output),
                                    "-map", "0:a:0", "-f", "null", "-"],
                                   capture_output=True, timeout=30)
            self.assertEqual(audio.returncode, 0)
            eight = compose_comparison(source, [source] * 8,
                                       root / "eight.mp4", width=640, height=360)
            self.assertTrue(verify_video(eight))
            short = root / "short.mp4"
            subprocess.run([ffmpeg_path(), "-y", "-v", "error", "-i", str(source),
                            "-t", "0.5", str(short)], check=True, timeout=30)
            with self.assertRaises(ValueError):
                compose_comparison(source, [short], root / "bad.mp4",
                                   width=640, height=360)
            self.assertFalse((root / "bad.mp4").exists())

    def test_cli_verify_prepared_job(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = prepare_job(Path("assets/demo/fullbody-source.mp4"), [
                Path("assets/demo/fullbody-reference-2.png")],
                "upper_body", Path(".roilook/models"), root)
            result = subprocess.run([
                str(Path(".venv/Scripts/python.exe").resolve()),
                "-m", "roilook.multichar_cli", "verify", "--job", str(job),
            ], capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["characters"], 1)

    def test_product_region_restores_source_pixels_and_keeps_raw_render(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Path("assets/demo/source-with-audio.mp4").resolve()
            generated = root / "generated.mp4"
            original_capture = cv2.VideoCapture(str(source))
            _, original_frame = original_capture.read()
            duration = original_capture.get(cv2.CAP_PROP_FRAME_COUNT) / original_capture.get(cv2.CAP_PROP_FPS)
            original_capture.release()
            width, height = original_frame.shape[1], original_frame.shape[0]
            subprocess.run([
                ffmpeg_path(), "-y", "-v", "error", "-f", "lavfi",
                "-i", f"color=c=blue:s={width}x{height}:r=10:d={duration}", "-c:v", "libx264",
                "-pix_fmt", "yuv420p", str(generated),
            ], check=True, timeout=30)
            box = [width // 4, height // 4, width // 2, height // 2]
            output = protect_product(source, generated,
                                     [{"second": 0, "box": box}],
                                     root / "protected.mp4", feather=0)
            self.assertTrue(verify_video(output))
            self.assertTrue(generated.is_file())
            capture = cv2.VideoCapture(str(output))
            _, frame = capture.read()
            capture.release()
            center = frame[height // 2, width // 2]
            corner = frame[10, 10]
            self.assertLess(abs(int(center[0]) - int(original_frame[height // 2, width // 2, 0])), 15)
            self.assertGreater(int(corner[0]), 200)  # blue outside restored rectangle
            polygon = [[width // 4, height // 4], [3 * width // 4, height // 4],
                       [width // 2, 3 * height // 4]]
            with self.assertRaises(ValueError):
                protect_product(source, generated, [
                    {"second": 0, "polygon": polygon},
                    {"second": 1, "polygon": [*polygon, [width // 2, height // 2]]},
                ], root / "bad-polygon.mp4")
            self.assertTrue(protect_product(source, generated, [
                {"second": 0, "polygon": polygon},
                {"second": duration, "polygon": polygon},
            ], root / "polygon.mp4").is_file())

    def test_render_job_resumes_verified_character_and_builds_grid(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = prepare_job(Path("assets/demo/fullbody-source.mp4"), [
                Path("assets/demo/fullbody-reference-2.png")],
                "upper_body", Path(".roilook/models"), root / "jobs")
            repo = root / "wan"
            weights = root / "weights"
            process = root / "process"
            weights.mkdir()
            (weights / "placeholder.safetensors").write_bytes(b"stub")
            for path in (process / "det/yolov10m.onnx",
                         process / "pose2d/vitpose_h_wholebody.onnx",
                         process / "sam2/sam2_hiera_large.pt"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"stub")
            preprocess = repo / "wan/modules/animate/preprocess/preprocess_data.py"
            preprocess.parent.mkdir(parents=True)
            preprocess.write_text(
                "import pathlib,sys\n"
                "a=sys.argv\n"
                "p=pathlib.Path(a[a.index('--save_path')+1]);p.mkdir(parents=True,exist_ok=True)\n"
                "(p/'source.txt').write_text(a[a.index('--video_path')+1])\n",
                encoding="utf-8")
            generate = repo / "generate.py"
            generate.write_text(
                "import pathlib,shutil,sys\n"
                "a=sys.argv\n"
                "p=pathlib.Path(a[a.index('--src_root_path')+1])\n"
                "shutil.copy2((p/'source.txt').read_text(),a[a.index('--save_file')+1])\n",
                encoding="utf-8")
            python = str(Path(".venv/Scripts/python.exe").resolve())
            comparison = render_job(job, repo, weights, process, python)
            self.assertTrue(verify_video(comparison))
            self.assertTrue((job / "renders/character-01/render-result.json").is_file())
            report = json.loads((job / "run-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "completed_needs_visual_review")
            self.assertFalse(report["render_timings"][0]["reused_verified_result"])
            generate.write_text("raise RuntimeError('should be skipped')\n", encoding="utf-8")
            self.assertEqual(render_job(job, repo, weights, process, python), comparison)
            report = json.loads((job / "run-report.json").read_text(encoding="utf-8"))
            self.assertTrue(report["render_timings"][0]["reused_verified_result"])
            with self.assertRaises(RuntimeError):
                render_job(job, repo, weights, process, python,
                           retry_characters=[1])
            report = json.loads((job / "run-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "rendering")
            self.assertFalse((job / "renders/character-01/render-result.json").exists())


if __name__ == "__main__":
    unittest.main()
