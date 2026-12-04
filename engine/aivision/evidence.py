"""Evidence crops: small JPEGs of counted vehicles, saved locally for review.

Crops are opt-in. They contain picture content from the source video (number
plates, people), so they stay on this machine and are only written when the
user asks for them.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .schema import Rect

CROP_PADDING = 0.15
CROP_MAX_EDGE = 480
CROP_JPEG_QUALITY = 90


def crop_box(box: Rect, width: int, height: int, padding: float = CROP_PADDING) -> tuple[int, int, int, int]:
    """Pixel (x1, y1, x2, y2) of a normalized box padded on every side, clamped to the frame."""
    pad_x, pad_y = box.width * padding, box.height * padding
    x1 = max(0, round((box.left - pad_x) * width))
    y1 = max(0, round((box.top - pad_y) * height))
    x2 = min(width, round((box.right + pad_x) * width))
    y2 = min(height, round((box.bottom + pad_y) * height))
    return x1, y1, max(x2, x1 + 1), max(y2, y1 + 1)


def save_crop(frame_bgr: np.ndarray, box: Rect, path: Path) -> None:
    import cv2

    height, width = frame_bgr.shape[:2]
    x1, y1, x2, y2 = crop_box(box, width, height)
    crop = frame_bgr[y1:y2, x1:x2]
    scale = CROP_MAX_EDGE / max(crop.shape[:2])
    if scale < 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, CROP_JPEG_QUALITY])
    if not ok:
        raise ValueError("crop encoding failed")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.tobytes())
