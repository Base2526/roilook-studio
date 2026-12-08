from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from roilook.batch import create_manifest, run_manifest
from roilook.media import VideoResult


class BatchTest(unittest.TestCase):
    def test_manifest_freezes_character_version_and_image(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "run.json"
            original = Path("assets/demo/portrait-2.png")
            data = create_manifest(
                Path("assets/demo/source-with-audio.mp4"),
                [original],
                root / "out",
                manifest,
                details=[{"name": "ผู้ขายสีฟ้า", "version": 3}],
                snapshot=True,
            )
            job = data["jobs"][0]
            self.assertEqual(job["character_version"], 3)
            self.assertIn("-v3.mp4", job["output"])
            self.assertTrue(Path(job["character"]).is_file())
            self.assertNotEqual(Path(job["character"]), original.resolve())

    def test_failed_job_is_identified_and_only_it_retries(self) -> None:
        source = Path("assets/demo/source-with-audio.mp4")
        faces = [Path("assets/demo/portrait-2.png"), Path("assets/demo/portrait-3.png")]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "jobs.json"
            create_manifest(source, faces, root / "out", manifest)
            seen: list[str] = []
            def fake_process(_input, character, output, _cache, _progress, _control, _state):
                seen.append(character.name)
                if character.name == "portrait-3.png" and seen.count("portrait-3.png") == 1:
                    raise RuntimeError("test failure")
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"video")
                return VideoResult(output, 1, 10, 512, 512)
            with patch("roilook.batch.process_video", side_effect=fake_process), patch("roilook.batch.verify_video", return_value=True):
                first = run_manifest(manifest, root / "models")
                self.assertEqual([j["status"] for j in first["jobs"]], ["completed", "failed"])
                second = run_manifest(manifest, root / "models")
                self.assertEqual([j["status"] for j in second["jobs"]], ["completed", "completed"])
            self.assertEqual(seen, ["portrait-2.png", "portrait-3.png", "portrait-3.png"])


if __name__ == "__main__":
    unittest.main()
