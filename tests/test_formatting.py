import unittest

import numpy as np

from roilook.formatting import OUTPUT_SIZES, compose, safe_rect


class FormattingTest(unittest.TestCase):
    def test_both_ratios_and_safe_area(self) -> None:
        frame = np.full((240, 320, 3), 120, dtype=np.uint8)
        for width, height in OUTPUT_SIZES.values():
            canvas = compose(frame, width, height)
            self.assertEqual(canvas.shape, (height, width, 3))
            left, top, right, bottom = safe_rect(width, height)
            self.assertTrue(0 < left < right < width)
            self.assertTrue(0 < top < bottom < height)
            self.assertEqual(tuple(canvas[height // 2, width // 2]), (120, 120, 120))


if __name__ == "__main__":
    unittest.main()
