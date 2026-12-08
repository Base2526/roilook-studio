import unittest
from pathlib import Path

import cv2
import numpy as np

from roilook.engine import FaceLandmarker, FaceNotFound, ensure_landmarker_model


class FaceDetectionTests(unittest.TestCase):
    def test_small_face_inside_wide_screen_recording(self) -> None:
        source = cv2.imread(str(Path("assets/demo/portrait-1.png")))
        self.assertIsNotNone(source)
        frame = np.zeros((720, 1250, 3), dtype=np.uint8)
        frame[200:400, 420:620] = cv2.resize(source, (200, 200))
        landmarker = FaceLandmarker(ensure_landmarker_model(Path(".roilook/models")))
        try:
            points = landmarker.detect(frame)
            self.assertGreaterEqual(len(points), 468)
            self.assertGreater(float(points[:, 0].mean()), 420)
            self.assertLess(float(points[:, 0].mean()), 620)
            self.assertGreater(float(points[:, 1].mean()), 200)
            self.assertLess(float(points[:, 1].mean()), 400)
            with self.assertRaises(FaceNotFound):
                landmarker.detect(np.zeros_like(frame))
        finally:
            landmarker.close()


if __name__ == "__main__":
    unittest.main()
