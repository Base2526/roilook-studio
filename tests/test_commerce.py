"""Product card persistence and safe-area output."""

from pathlib import Path
import tempfile
import unittest

import numpy as np

from roilook.commerce import ProductCatalog, render_product_card
from roilook.formatting import safe_rect


class CommerceTests(unittest.TestCase):
    def test_catalog_and_card_stay_inside_safe_area(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            catalog = ProductCatalog(Path(directory) / "products.json")
            product = catalog.add("ครีมตัวอย่าง", "199 บาท", "สั่งซื้อเลย")
            self.assertEqual(ProductCatalog(catalog.path).list()[0]["id"], product["id"])
            for width, height in ((540, 960), (960, 540)):
                blank = np.zeros((height, width, 3), dtype=np.uint8)
                result = render_product_card(blank, product)
                self.assertTrue(np.any(result != blank))
                left, top, right, bottom = safe_rect(width, height)
                self.assertFalse(np.any(result[:top] != blank[:top]))
                self.assertFalse(np.any(result[bottom + 1:] != blank[bottom + 1:]))
                self.assertFalse(np.any(result[:, :left] != blank[:, :left]))
                self.assertFalse(np.any(result[:, right + 1:] != blank[:, right + 1:]))
            catalog.delete(product["id"])
            self.assertEqual(catalog.list(), [])


if __name__ == "__main__":
    unittest.main()
