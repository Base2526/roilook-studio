import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from roilook.fullbody import create_local_bundle
from roilook.fullbody_backend import plan_wan_animation, plan_wan_replacement, publish_rendered_video
from roilook.media import ffmpeg_path, verify_video


class FullBodyBackendTests(unittest.TestCase):
    def test_plan_requires_real_files_and_never_executes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = create_local_bundle(
                Path("assets/demo/fullbody-source.mp4"),
                Path("assets/demo/fullbody-reference-2.png"),
                "full_body", Path(".roilook/models"), root / "bundles")
            repo = root / "wan"
            weights = root / "weights"
            process = root / "process"
            output = root / "output"
            weights.mkdir()
            (weights / "placeholder.safetensors").write_bytes(b"stub")
            for path in (
                repo / "generate.py",
                repo / "wan/modules/animate/preprocess/preprocess_data.py",
                process / "det/yolov10m.onnx",
                process / "pose2d/vitpose_h_wholebody.onnx",
                process / "sam2/sam2_hiera_large.pt",
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"stub")
            stages, source, silent = plan_wan_replacement(
                bundle, repo, weights, process, output, sys.executable)
            self.assertEqual([stage.name for stage in stages], ["preprocess", "generate"])
            self.assertIn("--replace_flag", stages[0].argv)
            self.assertIn("--replace_flag", stages[1].argv)
            self.assertEqual(source, bundle / "source.mp4")
            self.assertEqual(silent, output.resolve() / "generated-silent.mp4")
            self.assertFalse(output.exists())
            animate, _, _ = plan_wan_animation(
                bundle, repo, weights, process, output, sys.executable)
            self.assertNotIn("--replace_flag", animate[0].argv)
            self.assertNotIn("--replace_flag", animate[1].argv)
            self.assertNotIn("--retarget_flag", animate[0].argv)
            basic, _, _ = plan_wan_animation(
                bundle, repo, weights, process, output, sys.executable, "basic")
            self.assertIn("--retarget_flag", basic[0].argv)
            with self.assertRaises(FileNotFoundError):
                plan_wan_animation(bundle, repo, weights, process, output,
                                   sys.executable, "enhanced")
            run = subprocess.run([
                sys.executable, "-m", "roilook.fullbody_gpu", "--bundle", str(bundle),
                "--wan-repo", str(repo), "--model-dir", str(weights),
                "--preprocess-models", str(process), "--output-dir", str(output),
            ], capture_output=True, text=True, timeout=15, check=True)
            self.assertEqual(json.loads(run.stdout)["status"], "planned_only")
            self.assertFalse(output.exists())
            (process / "det/yolov10m.onnx").unlink()
            with self.assertRaises(FileNotFoundError):
                plan_wan_replacement(bundle, repo, weights, process, output, sys.executable)

    def test_audio_publication_preserves_source_track_and_rejects_duration_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Path("assets/demo/source-with-audio.mp4").resolve()
            silent = root / "silent.mp4"
            subprocess.run([ffmpeg_path(), "-y", "-v", "error", "-i", str(source),
                            "-an", "-c:v", "copy", str(silent)], check=True, timeout=30)
            output = publish_rendered_video(silent, source, root / "published.mp4")
            self.assertTrue(verify_video(output))
            probe = subprocess.run([ffmpeg_path(), "-v", "error", "-i", str(output),
                                    "-map", "0:a:0", "-f", "null", "-"],
                                   capture_output=True, timeout=30)
            self.assertEqual(probe.returncode, 0)
            short = root / "short.mp4"
            subprocess.run([ffmpeg_path(), "-y", "-v", "error", "-i", str(silent),
                            "-t", "0.5", "-c:v", "copy", str(short)], check=True, timeout=30)
            with self.assertRaises(ValueError):
                publish_rendered_video(short, source, root / "bad.mp4")
            self.assertFalse((root / "bad.mp4").exists())


if __name__ == "__main__":
    unittest.main()
