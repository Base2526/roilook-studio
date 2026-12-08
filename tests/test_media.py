"""Regression checks for playable output validation."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from roilook.media import ffmpeg_path, verify_video


class VerifyVideoTests(unittest.TestCase):
    def test_audio_only_mp4_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audio-only.mp4"
            subprocess.run(
                [ffmpeg_path(), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", "aac", str(path)],
                check=True, timeout=15,
            )
            self.assertFalse(verify_video(path))


if __name__ == "__main__":
    unittest.main()
