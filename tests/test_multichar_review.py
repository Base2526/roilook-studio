import json
from pathlib import Path
import shutil
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from roilook.fullbody import _sha256
from roilook.multichar import compose_comparison, prepare_job
from roilook.multichar_review import CHECKS, export_approved, review_media, save_review
from roilook.multichar_review_ui import MultiCharacterReviewDialog


class MultiCharacterReviewTests(unittest.TestCase):
    def test_review_blocks_export_until_all_checks_pass_and_detects_changes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = prepare_job(Path("assets/demo/fullbody-source.mp4"), [
                Path("assets/demo/fullbody-reference-2.png")],
                "upper_body", Path(".roilook/models"), root / "jobs")
            manifest = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
            bundle = job / manifest["characters"][0]["bundle"]
            source = bundle / "source.mp4"
            render = job / "renders/character-01/roilook-fullbody.mp4"
            render.parent.mkdir(parents=True)
            shutil.copyfile(source, render)
            comparison = compose_comparison(source, [render], job / "comparison.mp4",
                                            width=640, height=360)
            (job / "run-report.json").write_text(json.dumps({
                "schema": "roilook-multichar-result-v1",
                "status": "completed_needs_visual_review",
                "comparison_sha256": _sha256(comparison),
                "product_overlay_used": False,
            }), encoding="utf-8")
            _source, videos, _comparison = review_media(job)
            self.assertEqual(videos, [render])
            output = root / "approved.mp4"
            with self.assertRaises(FileNotFoundError):
                export_approved(job, output)
            checks = {key: True for key in CHECKS}
            checks["product_text"] = False
            result = save_review(job, [{"checks": checks, "notes": "Logo changed"}])
            self.assertEqual(result["status"], "needs_fix")
            with self.assertRaises(ValueError):
                export_approved(job, output)
            checks["product_text"] = True
            self.assertEqual(save_review(job, [{"checks": checks}])["status"], "approved")
            app = QApplication.instance() or QApplication([])
            dialog = MultiCharacterReviewDialog(job)
            dialog.slider.setValue(5)
            app.processEvents()
            self.assertEqual(dialog.slider.value(), 5)
            self.assertTrue(all(box.isChecked() for box in dialog.checkboxes.values()))
            dialog.close()
            self.assertEqual(export_approved(job, output), output.resolve())
            self.assertEqual(_sha256(output), _sha256(comparison))
            with render.open("ab") as stream:
                stream.write(b"changed")
            with self.assertRaises(ValueError):
                export_approved(job, root / "changed.mp4")


if __name__ == "__main__":
    unittest.main()
