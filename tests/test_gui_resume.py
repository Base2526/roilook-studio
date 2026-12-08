import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication

from roilook.app import MainWindow
from roilook.batch import create_manifest


class GuiResumeTest(unittest.TestCase):
    def test_multichar_panel_prepares_portable_job(self) -> None:
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                window = MainWindow()
                panel = window.multichar_panel
                panel.model_cache = Path(".roilook/models")
                panel.source.setText(str(Path("assets/demo/fullbody-source.mp4").resolve()))
                panel.characters.setPlainText(str(Path("assets/demo/fullbody-reference-2.png").resolve()))
                panel.destination.setText(str(Path(directory) / "multi"))
                panel._prepare()
                deadline = time.monotonic() + 20
                while not panel.job.text() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                self.assertTrue(panel.job.text(), panel.status.text())
                self.assertTrue((Path(panel.job.text()) / "manifest.json").is_file())
                self.assertIn("เตรียมชุดงานแล้ว", panel.status.text())
                window.close()

    def test_fullbody_panel_prepares_local_handoff_without_rendering(self) -> None:
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                window = MainWindow()
                panel = window.fullbody_panel
                panel.model_cache = Path(".roilook/models")
                panel.source_edit.setText(str(Path("assets/demo/fullbody-source.mp4").resolve()))
                panel.character_edit.setText(str(Path("assets/demo/fullbody-reference-2.png").resolve()))
                panel.mode.setCurrentIndex(1)
                panel.destination_edit.setText(str(Path(directory) / "handoffs"))
                panel._start("analyze")
                deadline = time.monotonic() + 15
                while not panel.bundle_button.isEnabled() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                self.assertTrue(panel.bundle_button.isEnabled(), panel.status.text())
                self.assertIn("ยังไม่มีผลลัพธ์เปลี่ยนทั้งตัว", panel.report.toPlainText())
                panel._start("bundle")
                while "สร้างชุดงานในเครื่องแล้ว" not in panel.status.text() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                self.assertIn("สร้างชุดงานในเครื่องแล้ว", panel.status.text())
                self.assertEqual(len(list((Path(directory) / "handoffs").glob("roilook-fullbody-*/manifest.json"))), 1)
                window.close()

    def test_missing_face_keeps_source_preview_but_output_is_safe(self) -> None:
        app = QApplication.instance() or QApplication([])
        _ = app
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                window = MainWindow()
                live_dir = Path(directory) / "live-test"
                live_dir.mkdir()
                source = QPixmap(320, 240)
                source.fill(QColor("red"))
                self.assertTrue(source.save(str(live_dir / "original.jpg")))
                (live_dir / "status.json").write_text(json.dumps({
                    "state": "face_missing", "fps": 0, "latency_ms": 120,
                    "updated_at": time.time(),
                }), encoding="utf-8")
                window.live_dir = live_dir
                window._poll_live()
                self.assertFalse(window.original_preview.pixmap().isNull())
                self.assertEqual(window.processed_preview.text(), "ไม่พบใบหน้า")
                self.assertEqual(window.output_window.image.text(), "ไม่พบใบหน้า")
                self.assertTrue(window.output_window.image.pixmap().isNull())
                self.assertIn("ไม่พบใบหน้า", window.live_status.text())
                window._stop_live()
                self.assertEqual(window.original_preview.text(), "ภาพต้นฉบับ")
                self.assertEqual(window.processed_preview.text(), "ภาพ AI")
                window.close()

    def test_first_launch_shows_five_live_characters(self) -> None:
        app = QApplication.instance() or QApplication([])
        _ = app
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                first = MainWindow()
                self.assertEqual(first.tabs.count(), 10)
                self.assertEqual(first.character_list.count(), 5)
                self.assertEqual(first.live_character.count(), 5)
                self.assertFalse(first.fullbody_panel.bundle_button.isEnabled())
                self.assertIn("5 แบบ", first.library_count.text())
                first.close()
                second = MainWindow()
                self.assertEqual(second.live_character.count(), 5)
                second.close()

    def test_last_queue_reappears_after_reopening(self) -> None:
        app = QApplication.instance() or QApplication([])
        _ = app
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                data = Path(directory) / "RoiLook Studio"
                run_dir = data / "runs"
                manifest = run_dir / "run-test.json"
                create_manifest(
                    Path("assets/demo/source-with-audio.mp4"),
                    [Path("assets/demo/portrait-2.png")],
                    data / "outputs",
                    manifest,
                )
                (data / "last-run.txt").write_text(str(manifest), encoding="utf-8")
                first = MainWindow()
                self.assertEqual(first.jobs_table.rowCount(), 1)
                self.assertTrue(first.resume_button.isEnabled())
                first.close()
                second = MainWindow()
                self.assertEqual(second.jobs_table.rowCount(), 1)
                self.assertEqual(second.manifest_path, manifest)
                self.assertIn("รอทำต่อ 1", second.batch_status.text())
                second.close()


if __name__ == "__main__":
    unittest.main()
