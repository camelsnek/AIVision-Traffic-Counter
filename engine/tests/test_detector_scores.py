"""Detector post-processing without a model: synthetic RF-DETR outputs."""

from __future__ import annotations

import numpy as np
import pytest

from aivision.detector import COCO_VEHICLES, VehicleDetector, vehicle_scores
from aivision.geometry import FULL_FRAME

CAR, MOTORCYCLE, BUS, TRUCK = 3, 4, 6, 8
NUM_CLASSES = 91


def logit(p: float) -> float:
    return float(np.log(p / (1 - p)))


def queries(*rows: dict[int, float]) -> np.ndarray:
    """One query per row; classes not listed get a negligible score."""
    logits = np.full((len(rows), NUM_CLASSES), logit(1e-4), dtype=np.float32)
    for i, row in enumerate(rows):
        for class_id, p in row.items():
            logits[i, class_id] = logit(p)
    return logits


def test_max_mode_uses_best_class():
    best, conf, _ = vehicle_scores(queries({CAR: 0.3, TRUCK: 0.3}), "max")
    assert conf[0] == pytest.approx(0.3, abs=1e-3)


def test_combined_mode_keeps_a_van_split_between_classes():
    best, conf, _ = vehicle_scores(queries({CAR: 0.3, TRUCK: 0.3}), "combined")
    assert conf[0] == pytest.approx(1 - 0.7 * 0.7, abs=1e-3)


def test_combined_never_lowers_confidence_and_keeps_the_class():
    logits = queries({CAR: 0.9}, {TRUCK: 0.6, BUS: 0.2}, {MOTORCYCLE: 0.05})
    best_max, conf_max, _ = vehicle_scores(logits, "max")
    best_comb, conf_comb, _ = vehicle_scores(logits, "combined")
    assert np.array_equal(best_max, best_comb)
    assert np.all(conf_comb >= conf_max - 1e-6)


def test_non_vehicle_classes_are_ignored():
    person = 1
    _, conf, _ = vehicle_scores(queries({person: 0.99}), "combined")
    assert conf[0] < 0.01


def test_postprocess_threshold_depends_on_mode():
    detector = object.__new__(VehicleDetector)  # post-processing needs no model
    logits = queries({CAR: 0.3, TRUCK: 0.3})
    boxes = np.array([[0.5, 0.5, 0.2, 0.2]], dtype=np.float32)

    assert detector.postprocess(boxes, logits, FULL_FRAME, 0.35, "max") == []
    [det] = detector.postprocess(boxes, logits, FULL_FRAME, 0.35, "combined")
    assert det.vehicle_class in COCO_VEHICLES.values()
    assert det.confidence == pytest.approx(0.51, abs=1e-3)
    assert (det.x1, det.y1, det.x2, det.y2) == pytest.approx((0.4, 0.4, 0.6, 0.6))
