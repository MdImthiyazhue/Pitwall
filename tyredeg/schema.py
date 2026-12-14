"""The canonical race dataset every source is mapped into.

One row per driver-lap in ``laps``; session context in the other frames. All
timestamps are timezone-naive UTC so that lap windows, race control messages and
weather samples can be joined on time.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

LAP_COLUMNS = {
    "driver": "str",          # three-letter code, e.g. VER
    "driver_number": "Int64",
    "team": "str",
    "team_colour": "str",
    "lap": "Int64",
    "lap_start": "datetime64[ns]",
    "lap_end": "datetime64[ns]",
    "lap_time_s": "float",
    "s1_s": "float", "s2_s": "float", "s3_s": "float",
    "speed_trap_kph": "float",
    "pit_in": "bool",         # lap ends in the pit lane (in-lap)
    "pit_out": "bool",        # lap starts from the pit lane (out-lap)
    "stint": "Int64",
    "compound": "str",
    "tyre_age": "float",      # laps on this set at the end of this lap (FastF1 'TyreLife' convention)
    "fresh_tyre": "boolean",  # set was new when fitted
    "position": "Int64",
    "deleted": "bool",        # lap time deleted by race control (track limits)
}
RACE_CONTROL_COLUMNS = ["date", "lap", "category", "flag", "scope", "sector", "driver_number", "message"]
WEATHER_COLUMNS = ["date", "air_temp_c", "track_temp_c", "humidity", "rainfall", "wind_speed"]
PIT_COLUMNS = ["driver_number", "lap", "pit_lane_s", "stop_s", "date"]


@dataclass
class RaceData:
    year: int
    event: str
    round: int
    total_laps: int
    source: str
    laps: pd.DataFrame
    race_control: pd.DataFrame
    weather: pd.DataFrame
    pits: pd.DataFrame
    results: pd.DataFrame = field(default_factory=pd.DataFrame)
    notes: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.year} {self.event}"


def conform_laps(df: pd.DataFrame) -> pd.DataFrame:
    """Add missing columns, cast types and order columns; raises if keys are missing."""
    df = df.copy()
    for key in ("driver", "lap", "lap_time_s"):
        if key not in df:
            raise ValueError(f"lap table is missing required column '{key}'")
    for col, dtype in LAP_COLUMNS.items():
        if col not in df:
            df[col] = pd.NA
        if dtype == "bool":
            df[col] = df[col].fillna(False).astype(bool)
        elif dtype.startswith("datetime"):
            df[col] = pd.to_datetime(df[col], utc=True).dt.tz_localize(None).dt.as_unit("ns")
        elif dtype == "float":
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        else:
            df[col] = df[col].astype(dtype)
    df["compound"] = df["compound"].fillna("UNKNOWN").str.upper()
    extra = [c for c in df.columns if c not in LAP_COLUMNS]
    return df[list(LAP_COLUMNS) + extra].sort_values(["driver", "lap"]).reset_index(drop=True)


def naive_utc(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, format="mixed").dt.tz_localize(None).dt.as_unit("ns")
