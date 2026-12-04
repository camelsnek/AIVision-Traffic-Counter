from __future__ import annotations

import csv
import io

from aivision.export import events_csv, run_info, session_json, summary_csv
from aivision.schema import AnalysisConfig, CountEvent, CountingZone, Rect

ZONES = [CountingZone(id="z1", label="North", region=Rect(left=0, top=0, width=1, height=1))]
EVENT = CountEvent(seq=1, track_id=7, zone_id="z1", vehicle_class="car", direction="down", video_time=1.234)


def rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


def test_events_csv_carries_run_status():
    table = rows(events_csv([EVENT], ZONES, "stopped"))
    assert table[0][-1] == "run_status"
    assert table[1] == ["1.23", "North", "car", "down", "7", "", "0", "", "stopped"]


def test_events_csv_marks_uncertain_car_truck():
    van = EVENT.model_copy(update={"truck_share": 0.45, "uncertain_car_truck": True, "crop": "00001.jpg"})
    table = rows(events_csv([van], ZONES, "complete"))
    record = dict(zip(table[0], table[1], strict=True))
    assert record["truck_share"] == "0.450"
    assert record["uncertain_car_truck"] == "1"
    assert record["crop"] == "00001.jpg"


def test_summary_counts_uncertain_without_a_new_class():
    van = EVENT.model_copy(update={"uncertain_car_truck": True})
    table = rows(summary_csv([van, EVENT], ZONES, "standard-v1", "complete"))
    header, zone, _ = table
    record = dict(zip(header, zone, strict=True))
    assert record["car"] == "2"  # still counted as cars
    assert record["uncertain_car_truck"] == "1"


def test_summary_csv_with_zero_events_is_valid():
    table = rows(summary_csv([], ZONES, "standard-v1", "complete"))
    header, zone, total = table
    assert header[3] == "run_status"
    assert zone[:5] == ["North", "horizontal", "standard-v1", "complete", "0"]
    assert total[0] == "TOTAL" and total[4] == "0"


def test_session_json_marks_partial_runs():
    config = AnalysisConfig(zones=ZONES)
    run = run_info("error", frames=10, progress=0.25, analysed_seconds=5.0, error="decoder failed")
    body = session_json(
        file_name="clip.mp4", duration_seconds=20, engine=None, config=config, events=[EVENT], run=run
    )
    assert body["run"] == {
        "status": "error",
        "complete": False,
        "frames": 10,
        "progress": 0.25,
        "analysedSeconds": 5.0,
        "error": "decoder failed",
    }
    assert body["counts"]["total"] == 1


def test_run_info_complete_flag():
    assert run_info("complete", frames=1, progress=1.0, analysed_seconds=1.0)["complete"] is True
    assert run_info("stopped", frames=1, progress=0.5, analysed_seconds=1.0)["complete"] is False
