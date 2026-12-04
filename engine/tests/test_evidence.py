from __future__ import annotations

import numpy as np

from aivision.evidence import crop_box, save_crop
from aivision.schema import Rect


def test_crop_box_pads_and_clamps():
    assert crop_box(Rect(left=0.4, top=0.4, width=0.2, height=0.2), 1000, 500) == (370, 185, 630, 315)
    # A box at the frame corner is clamped instead of wrapping around.
    assert crop_box(Rect(left=0.0, top=0.0, width=0.1, height=0.1), 1000, 500)[:2] == (0, 0)


def test_save_crop_writes_a_small_jpeg(tmp_path):
    frame = np.zeros((2160, 3840, 3), dtype=np.uint8)
    target = tmp_path / "crops" / "00001.jpg"
    save_crop(frame, Rect(left=0.1, top=0.1, width=0.5, height=0.5), target)
    import cv2

    image = cv2.imread(str(target))
    assert image is not None and max(image.shape[:2]) <= 480
