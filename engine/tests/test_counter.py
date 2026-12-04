"""Counter and tracker behaviour on synthetic trajectories (no model, no video)."""

from __future__ import annotations

import pytest

from aivision.counter import TrafficCounter, crossing, crossing_direction
from aivision.schema import CountingZone, Detection, Rect
from aivision.tracker import ByteTracker

ZONE = CountingZone(
    id="z1",
    label="Zone 1",
    region=Rect(left=0.0, top=0.0, width=1.0, height=1.0),
    line_orientation="horizontal",
    line_offset=0.5,
)

# Half size of a synthetic vehicle box (normalized). Large enough that consecutive
# boxes still overlap (IoU association) at the slowest sampling rate tested.
BOX = 0.1


def det(cy: float, cx: float = 0.5, conf: float = 0.9) -> Detection:
    return Detection("car", conf, cx - BOX, cy - BOX, cx + BOX, cy + BOX)


def run(trajectory: list[tuple[float, list[Detection]]], tracker: ByteTracker | None = None):
    counter = TrafficCounter([ZONE], tracker or ByteTracker())
    events = []
    for t, detections in trajectory:
        _, new = counter.update(detections, t)
        events.extend(new)
    return events


def vehicle_moving_down(fps: float, speed: float = 0.6, start: float = 0.1, end: float = 0.9):
    """One vehicle moving down at `speed` frame-heights per second, sampled at `fps`."""
    frames = []
    t, y = 0.0, start
    while y <= end:
        frames.append((t, [det(y)]))
        t += 1 / fps
        y += speed / fps
    return frames


# ------------------------------------------------------------------ geometry


def test_crossing_progress_and_direction():
    assert crossing(ZONE, (0.5, 0.4), (0.5, 0.6)) == ("down", pytest.approx(0.5))
    assert crossing_direction(ZONE, (0.5, 0.6), (0.5, 0.4)) == "up"
    assert crossing(ZONE, (0.5, 0.1), (0.5, 0.4)) is None


def test_crossing_outside_bounded_line_is_ignored():
    narrow = ZONE.model_copy(update={"region": Rect(left=0.0, top=0.0, width=0.3, height=1.0)})
    assert crossing(narrow, (0.5, 0.4), (0.5, 0.6)) is None


# ------------------------------------------------------------------ counting


@pytest.mark.parametrize("fps", [5, 10, 15, 30])
def test_one_vehicle_counted_once_at_any_sampling_rate(fps):
    events = run(vehicle_moving_down(fps))
    assert len(events) == 1
    assert events[0].direction == "down"


@pytest.mark.parametrize("fps", [5, 10, 30])
def test_event_time_is_interpolated_crossing_instant(fps):
    # y(t) = 0.1 + 0.6 t crosses 0.5 at t = 2/3 s regardless of the sampling rate.
    events = run(vehicle_moving_down(fps))
    assert events[0].video_time == pytest.approx(2 / 3, abs=1e-3)


def test_crossing_between_first_and_second_detection_is_counted():
    # The vehicle appears just above the line and is below it on the next frame.
    trajectory = [(0.0, [det(0.45)]), (0.2, [det(0.55)]), (0.4, [det(0.65)]), (0.6, [det(0.75)])]
    events = run(trajectory)
    assert len(events) == 1
    assert events[0].video_time == pytest.approx(0.1, abs=1e-3)


def test_tentative_track_that_never_confirms_is_not_counted():
    # Two detections cross the line, then the track disappears before min_hits=3.
    events = run([(0.0, [det(0.45)]), (0.1, [det(0.55)]), (0.2, []), (0.3, [])])
    assert events == []


def test_snapshot_marks_zone_counted_only_after_event_is_emitted():
    counter = TrafficCounter([ZONE], ByteTracker())
    counter.update([det(0.45)], 0.0)
    tracks, events = counter.update([det(0.55)], 0.1)  # crossed while tentative
    assert events == [] and tracks[0].counted_zones == []
    tracks, events = counter.update([det(0.6)], 0.2)  # confirmed: pending flushes
    assert len(events) == 1 and tracks[0].counted_zones == ["z1"]


# ------------------------------------------------------------------ car/truck uncertainty


def scored(cy: float, car: float, truck: float) -> Detection:
    d = det(cy, conf=max(car, truck))
    d.vehicle_class = "truck" if truck > car else "car"
    d.car_score, d.truck_score = car, truck
    return d


def moving(car: float, truck: float):
    return [(i * 0.1, [scored(0.3 + 0.1 * i, car, truck)]) for i in range(5)]


def test_clear_car_is_not_flagged():
    [event] = run(moving(car=0.9, truck=0.1))
    assert event.vehicle_class == "car"
    assert event.truck_share == pytest.approx(0.1)
    assert not event.uncertain_car_truck


def test_van_split_between_car_and_truck_is_flagged_but_keeps_its_class():
    [event] = run(moving(car=0.55, truck=0.45))
    assert event.vehicle_class == "car"
    assert event.uncertain_car_truck
    assert event.truck_share == pytest.approx(0.45)


def test_class_flipping_between_frames_is_flagged():
    frames = [
        (i * 0.1, [scored(0.3 + 0.1 * i, *((0.8, 0.2) if i % 2 else (0.2, 0.8)))]) for i in range(5)
    ]
    [event] = run(frames)
    assert event.uncertain_car_truck


def test_bus_has_no_truck_share():
    frames = [(i * 0.1, [det(0.3 + 0.1 * i)]) for i in range(5)]
    for _, [d] in frames:
        d.vehicle_class = "bus"
    [event] = run(frames)
    assert event.truck_share is None and not event.uncertain_car_truck


# ------------------------------------------------------------------ tracker


@pytest.mark.parametrize("fps", [5, 30])
def test_coasting_limit_is_measured_in_video_seconds(fps):
    tracker = ByteTracker(max_coast_seconds=1.0)
    counter = TrafficCounter([ZONE], tracker)
    # 0.6 s of occlusion is within the limit at every sampling rate.
    for t, detections in [(i / fps, [det(0.3)]) for i in range(4)]:
        counter.update(detections, t)
    first_id = tracker.tracks[0].id
    t = 3 / fps
    while t < 3 / fps + 0.6:
        t += 1 / fps
        counter.update([], t)
    assert [tr.id for tr in tracker.tracks] == [first_id]
    # Past 1 s without a detection the track is retired, at every sampling rate.
    while t < 3 / fps + 1.2:
        t += 1 / fps
        counter.update([], t)
    assert tracker.tracks == []


def test_frame_count_limit_still_applies_without_video_time():
    tracker = ByteTracker(max_misses=2)
    for _ in range(3):
        tracker.update([det(0.3)])
    for _ in range(3):
        tracker.update([])
    assert tracker.tracks == []
