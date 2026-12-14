"""Open-Meteo client shared by the CLI report (report.py) and the ingest.

Stdlib only. One request covers every sector: Open-Meteo takes comma-separated
coordinates and answers with one location per pair, in order.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from typing import Callable, Sequence

TZ = "Europe/Kyiv"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
# The live endpoint serves roughly three months back; older goes to the archive.
FORECAST_MAX_PAST_DAYS = 90
FORECAST_MAX_DAYS = 16

# The pressure levels whose cloud cover gives the cloud base (cloud_base()):
# 1000 hPa is ~100–200 m above the front's ground, 700 hPa ~3 km.
CLOUD_LEVELS = (1000, 975, 950, 925, 900, 850, 800, 700)
CLOUD_FIELDS = ("surface_pressure", *(f"cloud_cover_{p}hPa" for p in CLOUD_LEVELS))
# Cover at which a level counts as the base: 60 % ≈ "broken", the aviation
# ceiling. The same definition as ukraine-map's weather layer.
CEILING_PCT = 60.0

HOURLY = (
    "temperature_2m", "apparent_temperature", "precipitation", "snowfall",
    "weather_code", "visibility", "cloud_cover_low", "wind_speed_10m",
    "wind_gusts_10m", "soil_moisture_3_to_9cm", "snow_depth",
    *CLOUD_FIELDS,
)

# A 429 here is mostly not our own quota. From a shared egress IP (a cloud
# session, a CI runner) other people's calls count against the same address,
# and Open-Meteo answers "Daily API request limit exceeded" for what turns out
# to be a per-minute limit: a retry ~30 s later has worked every time so far.
RETRY_DELAYS_S = (30, 60, 120)


class OpenMeteoError(RuntimeError):
    pass


def request_url(base: str, sectors: Sequence, start: date, end: date,
                fields: Sequence[str] = HOURLY) -> str:
    """Hourly fields for every sector, local Kyiv time, wind in m/s."""
    params = {
        "latitude": ",".join(f"{s.lat:.2f}" for s in sectors),
        "longitude": ",".join(f"{s.lon:.2f}" for s in sectors),
        "hourly": ",".join(fields),
        "wind_speed_unit": "ms",
        "timezone": TZ,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    return base + "?" + urllib.parse.urlencode(params, safe=",")


def _get(url: str) -> object:
    req = urllib.request.Request(url, headers={"User-Agent": "sbs-stats frontline-weather"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def fetch(url: str, *, delays: Sequence[float] = RETRY_DELAYS_S,
          sleep: Callable[[float], None] = time.sleep,
          get: Callable[[str], object] = _get) -> object:
    """GET and decode, retrying rate limits, 5xx and dropped connections."""
    last = ""
    for attempt in range(len(delays) + 1):
        try:
            return get(url)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                body = json.loads(body).get("reason", body)
            except ValueError:
                pass
            last = f"HTTP {e.code}: {body}"
            if e.code != 429 and e.code < 500:
                raise OpenMeteoError(last) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = f"unreachable: {getattr(e, 'reason', e)}"
        if attempt < len(delays):
            sleep(delays[attempt])
    raise OpenMeteoError(f"{last} (after {len(delays) + 1} attempts)")


def cloud_base(row: dict) -> float | None:
    """Cloud base above ground (m): the lowest height where the pressure-level
    cloud cover reaches CEILING_PCT, or None with no such level up to 700 hPa
    (~3 km) — or without the fields.

    Not a model output: Open-Meteo has no cloud base, and `cloud_cover_low`
    says how much of the sky is covered below ~3 km, not how low. Level
    heights from surface pressure by the hypsometric equation with a standard
    lapse rate; between the last level under the threshold and the first at
    or over it, the height where the cover crosses it, from 0 % at the ground.

    Source: ported from `cloudBase()` in js/weather-forecast.js of
    ukraine-map, https://github.com/TheMonstar/ukraine-map (as of commit
    7ad8795; the method came in with 764e3a4, its weather layer), the 60 %
    threshold and the height formula unchanged. Its output matches the
    original's on 4,320 sector-hours (2026-12-01 … 12-15). Changed here: the
    level heights use the 2 m temperature instead of a standard 15 °C, the
    levels go up to 700 hPa rather than 850, and fog isn't returned as a
    base of 0 (its cover sits below the 1000 hPa level; the drone rule reads
    fog from visibility).
    """
    ps = row.get("surface_pressure")
    if ps is None:
        return None
    t = row.get("temperature_2m")
    tk = (15.0 if t is None else float(t)) + 273.15
    prev_h, prev_c = 0.0, 0.0
    for p in CLOUD_LEVELS:  # surface upwards
        c = row.get(f"cloud_cover_{p}hPa")
        if p >= ps or c is None:
            continue  # below ground
        h = 29.27 * tk * math.log(ps / p)
        h = 29.27 * (tk - 0.0065 * h / 2) * math.log(ps / p)
        if c >= CEILING_PCT:
            base = prev_h + (h - prev_h) * (CEILING_PCT - prev_c) / max(1.0, c - prev_c)
            return float(round(base / 10) * 10)
        prev_h, prev_c = h, c
    return None


def hourly_rows(payload: object, n: int) -> list[list[dict]]:
    """Open-Meteo's column-wise `hourly` block → one row list per location,
    each row with its `cloud_base` derived (None without the level fields).

    One location comes back as an object, several as a list in request order.
    """
    items = payload if isinstance(payload, list) else [payload]
    if len(items) != n:
        raise OpenMeteoError(f"returned {len(items)} locations for {n} sectors")
    out = []
    for item in items:
        if item.get("error"):
            raise OpenMeteoError(f"error: {item.get('reason')}")
        cols = item["hourly"]
        times = cols["time"]
        rows = [{k: (v[i] if i < len(v) else None) for k, v in cols.items()}
                for i in range(len(times))]
        for row in rows:
            row["cloud_base"] = cloud_base(row)
        out.append(rows)
    return out
