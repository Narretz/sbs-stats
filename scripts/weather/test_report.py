"""Tests for the front-line weather report: the effect rules and the CLI plumbing.

No network: payloads are built here in Open-Meteo's column-wise shape.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assess  # noqa: E402
import openmeteo  # noqa: E402
import report  # noqa: E402
from assess import DEGRADED, OK, SEVERE  # noqa: E402
from sectors import SECTORS, find  # noqa: E402

CALM = {
    "temperature_2m": 10.0, "apparent_temperature": 8.0, "precipitation": 0.0,
    "snowfall": 0.0, "weather_code": 1, "visibility": 24000.0, "cloud_cover_low": 10,
    "wind_speed_10m": 3.0, "wind_gusts_10m": 6.0, "soil_moisture_3_to_9cm": 0.25,
    "snow_depth": 0.0,
}


def hour(**over) -> dict:
    return {**CALM, "time": "2026-10-10T12:00", **over}


def series(start: date, days: int, per_hour=None) -> list[dict]:
    """`days` days of hourly rows; per_hour(dt) → overrides for that hour."""
    out = []
    t = datetime.combine(start, datetime.min.time())
    for _ in range(days * 24):
        out.append({**CALM, "time": t.strftime("%Y-%m-%dT%H:%M"), **(per_hour(t) if per_hour else {})})
        t += timedelta(hours=1)
    return out


def payload(rows_per_location: list[list[dict]]):
    items = [{"latitude": 0, "longitude": 0,
              "hourly": {k: [r.get(k) for r in rows] for k in ("time", *openmeteo.HOURLY)}}
             for rows in rows_per_location]
    return items[0] if len(items) == 1 else items


# ── drone_hour ──────────────────────────────────────────────────────────────

# The hourly drone rules are pinned by a case file the app's vitest suite
# (src/utils/weatherRating.test.ts) runs too, so the two can't drift apart.
CASES = json.loads((assess.RULES_PATH.parent / "weatherRatingCases.json").read_text())


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["name"])
def test_drone_hour_shared_cases(case):
    level, reasons = assess.drone_hour({**CASES["base"], **case["hour"]})
    assert (level, [[lv, r] for lv, r in reasons]) == (case["level"], case["reasons"])


@pytest.mark.parametrize("case", CASES["day_cases"], ids=lambda c: c["name"])
def test_drone_day_shared_cases(case):
    def at(t):
        if t.hour in case["severe"]:
            return {"visibility": 300.0, "weather_code": 45}
        if t.hour in case["limited"]:
            return {"visibility": 2000.0}
        return {}
    s = assess.summarise_day(series(D, 1, at), D)
    assert s.drone_rating == case["rating"]
    assert s.drone_severe_hours == len(case["severe"])


def test_drone_hour_ignores_the_ground_fields():
    # The app's copy carries only the fields the drone rating reads; the extra
    # ones the CLI fetches must not change the answer.
    assert assess.drone_hour(hour()) == assess.drone_hour({**CASES["base"]}) == (OK, [])


# ── ground ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("wet72,soil,tmax,snow,want", [
    (2.0, 0.25, 12.0, 0.0, ("firm", OK)),
    (2.0, 0.36, 12.0, 0.0, ("soft", DEGRADED)),
    (2.0, 0.42, 12.0, 0.0, ("mud", SEVERE)),
    (30.0, 0.25, 12.0, 0.0, ("soft", DEGRADED)),   # soil lagging a downpour
    (30.0, None, 12.0, None, ("mud", SEVERE)),     # no soil field: rain decides
    (12.0, None, 12.0, None, ("soft", DEGRADED)),
    (30.0, 0.45, -3.0, 0.0, ("frozen", OK)),       # a day that never thaws
    (0.0, 0.30, -3.0, 0.40, ("deep snow", DEGRADED)),
])
def test_trafficability(wet72, soil, tmax, snow, want):
    assert assess.trafficability(wet72, soil, tmax, snow) == want


def test_exposure():
    assert assess.exposure(-26, -10) == ("extreme cold", SEVERE)
    assert assess.exposure(-16, -5) == ("cold", DEGRADED)
    assert assess.exposure(20, 35) == ("heat", DEGRADED)
    assert assess.exposure(2, 15) == ("", OK)


# ── summarise_day ───────────────────────────────────────────────────────────

D = date(2026, 10, 10)


def test_day_with_fog_to_midday_is_severe_with_a_cover_window():
    fog = lambda t: {"visibility": 300.0, "weather_code": 45} if t.date() == D and 8 <= t.hour < 14 else {}
    s = assess.summarise_day(series(D - timedelta(days=2), 3, fog), D)
    assert s.drone_severe_hours == 6
    assert s.drone_severe_weight == pytest.approx(7.23)
    assert s.drone_rating == "severe"
    assert s.fog_hours == 6
    assert [(w.start, w.end, w.reasons) for w in s.cover_windows] == [(8, 14, ["fog"])]
    assert s.bad


def test_single_severe_hour_is_not_a_window():
    gust = lambda t: {"wind_gusts_10m": 16.0} if t.date() == D and t.hour in (3, 9, 10) else {}
    s = assess.summarise_day(series(D, 1, gust), D)
    assert [(w.start, w.end) for w in s.cover_windows] == [(9, 11)]
    assert s.drone_rating == "ok"


def test_wet72_reads_back_two_days_and_drives_mud():
    rain = lambda t: {"precipitation": 0.5, "soil_moisture_3_to_9cm": None}
    s = assess.summarise_day(series(D - timedelta(days=2), 3, rain), D)
    assert s.wet72 == pytest.approx(36.0)
    assert s.going == "mud"
    assert s.bad


def test_wet72_is_none_without_the_lookback():
    s = assess.summarise_day(series(D, 1), D)
    assert s.wet72 is None


def test_hindcast_split():
    s = assess.summarise_day(series(D, 1), D, now=datetime(2026, 10, 10, 14, 30))
    assert (s.hindcast_hours, s.hours) == (15, 24)
    assert report._split_note(s) == "00–15h hindcast · 15–24h forecast"


def test_missing_day_is_none():
    assert assess.summarise_day(series(D, 1), D + timedelta(days=1)) is None


# ── plumbing ────────────────────────────────────────────────────────────────

def test_hourly_rows_single_and_multi():
    one = series(D, 1)
    got = report.hourly_rows(payload([one]), 1)[0][5]
    assert {k: got[k] for k in one[5]} == one[5]
    assert got["cloud_base"] is None  # no pressure levels in the payload
    two = report.hourly_rows(payload([one, series(D, 1, lambda t: {"precipitation": 1.0})]), 2)
    assert two[1][0]["precipitation"] == 1.0


def test_hourly_rows_count_mismatch_fails():
    with pytest.raises(SystemExit):
        report.hourly_rows(payload([series(D, 1)]), 2)


def test_build_url_picks_endpoint_and_lookback():
    url = report.build_url(SECTORS[:2], D, D + timedelta(days=1), today=D)
    assert url.startswith(report.FORECAST_URL)
    assert "start_date=2026-10-08" in url and "end_date=2026-10-11" in url
    assert "wind_speed_unit=ms" in url
    old = report.build_url(SECTORS[:1], date(2024, 2, 1), date(2024, 2, 3), today=D)
    assert old.startswith(report.ARCHIVE_URL)
    with pytest.raises(ValueError):
        report.build_url(SECTORS[:1], date(2024, 2, 1), D, today=D)
    with pytest.raises(ValueError):
        report.build_url(SECTORS[:1], D, D + timedelta(days=20), today=D)


def test_find_sectors():
    assert [s.key for s in find(["pokrovsk", "Kursk"])] == ["N-Slobozhanshchyna", "Pokrovsk"]
    assert len(find(None)) == len(SECTORS)
    with pytest.raises(ValueError):
        find(["Atlantis"])


def test_cli_renders_saved_payload(tmp_path, capsys):
    # 00–10h: night hours weigh less, and these eleven still make a severe day.
    fog = lambda t: {"visibility": 300.0, "weather_code": 45} if t.date() == D and t.hour < 11 else {}
    rows = [series(D - timedelta(days=2), 4, fog if i == 1 else None) for i in range(len(SECTORS))]
    path = tmp_path / "raw.json"
    path.write_text(json.dumps(payload(rows)))

    assert report.main(["--input", str(path), "--now", "2026-10-10T14:00"]) == 0
    out = capsys.readouterr().out
    assert "1/12 sectors with bad weather" in out
    assert f"* {SECTORS[1].key}" in out
    assert "00–11h fog" in out

    assert report.main(["--input", str(path), "--now", "2026-10-10T14:00", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    day = data["sectors"][1]["days"][0]
    assert day["drones"]["rating"] == "severe" and day["bad"]
    assert data["sectors"][0]["gsua"] == ["N-Slobozhanshchyna", "Kursk"]


def test_one_hour_lull_does_not_split_a_window():
    gust = lambda t: {"wind_gusts_10m": 16.0} if t.date() == D and t.hour in (2, 3, 5, 6, 9) else {}
    s = assess.summarise_day(series(D, 1, gust), D)
    assert [(w.start, w.end) for w in s.cover_windows] == [(2, 7)]


def test_save_then_input_one_sector(tmp_path, capsys, monkeypatch):
    fog = lambda t: {"visibility": 300.0} if t.date() == D and t.hour < 11 else {}
    rows = [series(D - timedelta(days=2), 4, fog if i == 7 else None) for i in range(len(SECTORS))]
    monkeypatch.setattr(report, "fetch", lambda url: payload(rows))
    path = tmp_path / "saved.json"
    assert report.main(["--save", str(path), "--now", "2026-10-10T09:00"]) == 0
    capsys.readouterr()

    # Re-rendered without --now: the saved fetch time keeps the split.
    assert report.main(["--input", str(path), "--sector", "Pokrovsk", "--days", "1"]) == 0
    out = capsys.readouterr().out
    assert "00–09h hindcast" in out
    assert "* Pokrovsk" in out and "1/1 sectors" in out


def test_vis_formatting():
    assert [report._vis(m) for m in (None, 20.0, 430.0, 9_900.0, 44_000.0)] == \
        ["–", "<0.1", "0.4", "9.9", ">10"]


def test_real_open_meteo_response(capsys):
    """A real fetch (2026-10-10 19:05 Kyiv), saved with --save: pins the
    response shape and that every requested field came back filled.
    The next morning's forecast had dense fog (20–40 m) over the Donbas."""
    path = Path(__file__).parent / "fixtures" / "live-2026-10-10.json"
    saved = json.loads(path.read_text())
    # Saved before the pressure levels were fetched: those are pinned by
    # test_ingest's cloud-base tests instead.
    for item in saved["response"]:
        for key in openmeteo.HOURLY:
            if key not in openmeteo.CLOUD_FIELDS:
                assert all(v is not None for v in item["hourly"][key]), key

    assert report.main(["--input", str(path), "--json"]) == 0
    data = {s["key"]: s for s in json.loads(capsys.readouterr().out)["sectors"]}
    today, tomorrow = data["Pokrovsk"]["days"]
    assert today["hindcast_hours"] == 20   # 00:00–19:00 are before 19:05
    assert tomorrow["hindcast_hours"] == 0
    # Eight hours of fog, 01–08, but night and early-morning hours: they weigh
    # 5.5 (day_hour_weights), under the day's line of 6. The hours stay severe
    # and the drone-denied window stands; the day as a whole is ok.
    assert tomorrow["drones"]["severe_hours"] == 8
    assert tomorrow["drones"]["severe_weighted"] == pytest.approx(5.5)
    assert tomorrow["drones"]["rating"] == "ok"
    assert tomorrow["cover_windows"] == [{"start": 1, "end": 9, "reasons": ["fog"]}]
    assert data["Orikhiv"]["days"][1]["drones"]["rating"] == "ok"


@pytest.mark.parametrize("when,days,past,want", [
    (None, 2, 0, ["2026-10-10", "2026-10-11"]),
    ("yesterday", 1, 0, ["2026-10-09"]),
    ("-2", 1, 0, ["2026-10-08"]),
    ("+1", 1, 0, ["2026-10-11"]),
    (None, 2, 3, ["2026-10-07", "2026-10-08", "2026-10-09", "2026-10-10", "2026-10-11"]),
    ("2025-01-20", 1, 1, ["2025-01-19", "2025-01-20"]),
])
def test_report_days(when, days, past, want):
    assert [d.isoformat() for d in report.report_days(D, when, days, past)] == want


def test_report_days_rejects_garbage():
    with pytest.raises(ValueError):
        report.report_days(D, "last week", 1, 0)
