import json
from pathlib import Path
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from roilook.product_mask_ui import ProductMaskEditor


class ProductMaskEditorTests(unittest.TestCase):
    def test_saves_equal_vertex_keyframes(self) -> None:
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "product-keyframes.json"
            editor = ProductMaskEditor(Path("assets/demo/source-with-audio.mp4"), target)
            editor.canvas.set_points([[30, 30], [100, 30], [100, 100], [30, 100]])
            editor._add()
            editor.slider.setValue(10)
            editor.canvas.set_points([[35, 35], [105, 35], [105, 105], [35, 105]])
            editor._add()
            app.processEvents()
            self.assertEqual(len(editor.keyframes), 2)
            editor._save()
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 2)
            self.assertEqual(len(data[0]["polygon"]), 4)
            editor.close()


if __name__ == "__main__":
    unittest.main()
