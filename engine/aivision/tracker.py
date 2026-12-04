"""ByteTrack multi-object tracker (self-contained, numpy + scipy).

Why ByteTrack instead of the old greedy matcher:
* a constant-velocity Kalman filter predicts where each vehicle moves, so
  tracks survive occlusions and short detection drop-outs;
* low-confidence detections are used in a second association pass to keep
  existing tracks alive (they never start new tracks), which is what stops
  a partially hidden car from being split into two tracks and counted twice;
* matching is globally optimal (Hungarian) rather than greedy.

Reference: Zhang et al., "ByteTrack: Multi-Object Tracking by Associating
Every Detection Box", ECCV 2022.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from .schema import VEHICLE_CLASSES, Detection, VehicleClass

# --------------------------------------------------------------------- Kalman


class KalmanBox:
    """Constant-velocity Kalman filter over (cx, cy, aspect, height)."""

    _F = np.eye(8)
    _F[:4, 4:] = np.eye(4)
    _H = np.eye(4, 8)
    _STD_POS = 1.0 / 20
    _STD_VEL = 1.0 / 160

    def __init__(self, measurement: np.ndarray) -> None:
        self.mean = np.r_[measurement, np.zeros(4)]
        h = measurement[3]
        std = [
            2 * self._STD_POS * h, 2 * self._STD_POS * h, 1e-2, 2 * self._STD_POS * h,
            10 * self._STD_VEL * h, 10 * self._STD_VEL * h, 1e-5, 10 * self._STD_VEL * h,
        ]
        self.cov = np.diag(np.square(std))

    def predict(self) -> None:
        h = self.mean[3]
        q = np.diag(np.square([
            self._STD_POS * h, self._STD_POS * h, 1e-2, self._STD_POS * h,
            self._STD_VEL * h, self._STD_VEL * h, 1e-5, self._STD_VEL * h,
        ]))
        self.mean = self._F @ self.mean
        self.cov = self._F @ self.cov @ self._F.T + q

    def update(self, measurement: np.ndarray) -> None:
        h = self.mean[3]
        r = np.diag(np.square([self._STD_POS * h, self._STD_POS * h, 1e-1, self._STD_POS * h]))
        s = self._H @ self.cov @ self._H.T + r
        gain = np.linalg.solve(s, (self.cov @ self._H.T).T).T
        self.mean = self.mean + gain @ (measurement - self._H @ self.mean)
        self.cov = self.cov - gain @ s @ gain.T

    @property
    def xyxy(self) -> np.ndarray:
        cx, cy, a, h = self.mean[:4]
        w = a * h
        return np.array([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2])

    @property
    def velocity(self) -> tuple[float, float]:
        return float(self.mean[4]), float(self.mean[5])


def _xyah(d: Detection) -> np.ndarray:
    w, h = d.x2 - d.x1, d.y2 - d.y1
    return np.array([(d.x1 + d.x2) / 2, (d.y1 + d.y2) / 2, w / max(h, 1e-6), h])


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Pairwise IoU between two (N, 4) and (M, 4) xyxy arrays."""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    lt = np.maximum(a[:, None, :2], b[None, :, :2])
    rb = np.minimum(a[:, None, 2:], b[None, :, 2:])
    wh = np.clip(rb - lt, 0, None)
    inter = wh[..., 0] * wh[..., 1]
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-12)


# ---------------------------------------------------------------------- track


@dataclass(eq=False)
class Track:
    id: int
    kalman: KalmanBox
    detection: Detection
    hits: int = 1
    #: Consecutive analysed frames without a matched detection.
    misses: int = 0
    #: Video time (s) of the latest matched detection, when the caller supplies time.
    last_seen: float | None = None
    confirmed: bool = False
    class_scores: dict[VehicleClass, float] = field(default_factory=lambda: dict.fromkeys(VEHICLE_CLASSES, 0.0))
    #: Summed raw car and truck scores over all matched detections.
    car_evidence: float = 0.0
    truck_evidence: float = 0.0

    def __post_init__(self) -> None:
        self.observe(self.detection)

    def observe(self, det: Detection) -> None:
        self.class_scores[det.vehicle_class] += det.confidence
        self.car_evidence += det.car_score
        self.truck_evidence += det.truck_score

    @property
    def truck_share(self) -> float | None:
        """truck / (car + truck) evidence: 0 = clearly a car, 1 = clearly a truck."""
        car, truck = self.car_evidence, self.truck_evidence
        if car + truck <= 0:  # detections without raw scores: fall back to votes
            car, truck = self.class_scores["car"], self.class_scores["truck"]
        return truck / (car + truck) if car + truck > 0 else None

    @property
    def box(self) -> np.ndarray:
        """Latest box: the matched detection, or the Kalman prediction while coasting."""
        if self.misses == 0:
            d = self.detection
            return np.array([d.x1, d.y1, d.x2, d.y2])
        return self.kalman.xyxy

    @property
    def center(self) -> tuple[float, float]:
        """Center of the latest real observation (used for line crossing)."""
        return self.detection.center

    @property
    def vehicle_class(self) -> VehicleClass:
        return max(self.class_scores, key=self.class_scores.__getitem__)


# -------------------------------------------------------------------- tracker


class ByteTracker:
    def __init__(
        self,
        high_threshold: float = 0.5,
        low_threshold: float = 0.15,
        new_track_threshold: float = 0.55,
        match_iou: float = 0.2,
        low_match_iou: float = 0.5,
        min_hits: int = 3,
        max_misses: int = 30,
        max_coast_seconds: float = 1.0,
    ) -> None:
        """`min_hits` counts real detections (evidence against detector flicker), so it
        stays a count. How long a confirmed track may coast without detections is a
        duration: `max_coast_seconds` of video time when `update` receives
        `video_time`, otherwise `max_misses` analysed frames. A frame-count limit
        would make occlusion tolerance depend on the sampling rate."""
        self.high_threshold = high_threshold
        self.low_threshold = low_threshold
        self.new_track_threshold = new_track_threshold
        self.match_iou = match_iou
        self.low_match_iou = low_match_iou
        self.min_hits = min_hits
        self.max_misses = max_misses
        self.max_coast_seconds = max_coast_seconds
        self.tracks: list[Track] = []
        self._next_id = 1
        self._now: float | None = None

    def _alive(self, track: Track) -> bool:
        if track.misses == 0:
            return True
        if not track.confirmed:
            return False  # unmatched tentative tracks die immediately
        if self._now is not None and track.last_seen is not None:
            return self._now - track.last_seen <= self.max_coast_seconds
        return track.misses <= self.max_misses

    def update(
        self, detections: list[Detection], video_time: float | None = None
    ) -> tuple[list[Track], list[Track]]:
        """Advances one analysed frame at `video_time` seconds (optional).

        Returns (matched tracks that received a detection this frame, all live tracks).
        """
        self._now = video_time
        for track in self.tracks:
            track.kalman.predict()

        high = [d for d in detections if d.confidence >= self.high_threshold]
        low = [d for d in detections if self.low_threshold <= d.confidence < self.high_threshold]

        # 1st pass: confirmed + tentative tracks against high-confidence detections.
        matched: list[Track] = []
        unmatched_tracks, unmatched_high = self._associate(self.tracks, high, self.match_iou, matched)

        # 2nd pass: remaining tracks that were recently seen, against low-confidence boxes.
        recent = [t for t in unmatched_tracks if t.misses == 0 or t.confirmed]
        stale = [t for t in unmatched_tracks if t not in recent]
        still_unmatched, _ = self._associate(recent, low, self.low_match_iou, matched)

        for track in still_unmatched + stale:
            track.misses += 1

        # Unmatched tentative tracks die immediately; confirmed ones coast.
        self.tracks = [t for t in self.tracks if self._alive(t)]

        for det in unmatched_high:
            if det.confidence >= self.new_track_threshold:
                self.tracks.append(Track(self._next_id, KalmanBox(_xyah(det)), det, last_seen=video_time))
                self._next_id += 1

        for track in self.tracks:
            if not track.confirmed and track.hits >= self.min_hits:
                track.confirmed = True

        return matched, self.tracks

    def _associate(
        self,
        tracks: list[Track],
        detections: list[Detection],
        min_iou: float,
        matched: list[Track],
    ) -> tuple[list[Track], list[Detection]]:
        if not tracks or not detections:
            return list(tracks), list(detections)

        predicted = np.array([t.kalman.xyxy for t in tracks])
        boxes = np.array([[d.x1, d.y1, d.x2, d.y2] for d in detections])
        iou = iou_matrix(predicted, boxes)
        # Class-agnostic on purpose: DETR occasionally flips car/truck, and the
        # track's class is a confidence-weighted vote over all its detections.
        cost = 1.0 - iou
        rows, cols = linear_sum_assignment(cost)

        used_tracks: set[int] = set()
        used_dets: set[int] = set()
        for r, c in zip(rows, cols, strict=True):
            if iou[r, c] < min_iou:
                continue
            track, det = tracks[r], detections[c]
            track.kalman.update(_xyah(det))
            track.detection = det
            track.hits += 1
            track.misses = 0
            track.last_seen = self._now
            track.observe(det)
            matched.append(track)
            used_tracks.add(r)
            used_dets.add(c)

        return (
            [t for i, t in enumerate(tracks) if i not in used_tracks],
            [d for i, d in enumerate(detections) if i not in used_dets],
        )
