import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from roilook.app import MainWindow
from roilook.batch import create_manifest
from roilook.video_compare import VideoCompareDialog


class VideoCompareTests(unittest.TestCase):
    def test_review_opens_actual_completed_mp4_and_seeks_both_videos(self) -> None:
        app = QApplication.instance() or QApplication([])
        source = Path("assets/demo/source-with-audio.mp4").resolve()
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                window = MainWindow()
                manifest = Path(directory) / "jobs.json"
                data = create_manifest(source, [Path("assets/demo/portrait-2.png")],
                                       Path(directory) / "outputs", manifest)
                data["jobs"][0]["status"] = "completed"
                data["jobs"][0]["output"] = str(source)
                import json
                manifest.write_text(json.dumps(data), encoding="utf-8")
                window.manifest_path = manifest
                window._populate_jobs()
                window.jobs_table.setCurrentCell(0, 0)
                with patch.object(VideoCompareDialog, "exec", return_value=0) as opened:
                    window._open_compare_result()
                    opened.assert_called_once()
                dialog = VideoCompareDialog(source, source, window)
                self.assertFalse(dialog.source_image.pixmap().isNull())
                self.assertFalse(dialog.output_image.pixmap().isNull())
                dialog.slider.setValue(1000)
                self.assertIn("1.0", dialog.time_label.text())
                dialog.close()
                window.close()


if __name__ == "__main__":
    unittest.main()
