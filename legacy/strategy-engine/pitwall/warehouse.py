"""SQLite warehouse (raw -> cleaned -> features), so priors, ML and backtests read local tables instead of re-downloading."""
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd

KEEP = ["Driver", "Team", "LapNumber", "Stint", "Compound", "TyreLife", "Position", "lap_s", "fuel_corr", "time_s",
        "PitInTime", "PitOutTime", "TrackStatus", "clean", "pit", "total_laps"]


def _con(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path)


def ingest(df, season, gp, path="data/pitwall.db"):
    d = df[[c for c in KEEP if c in df]].copy()
    d["PitInTime"] = d["PitInTime"].notna().astype(int)
    d["PitOutTime"] = d["PitOutTime"].notna().astype(int)
    d["clean"] = d["clean"].astype(int); d["pit"] = d["pit"].astype(int)
    d["season"], d["gp"] = int(season), gp
    with _con(path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS laps (Driver TEXT)")
        try:
            c.execute("DELETE FROM laps WHERE season=? AND gp=?", (int(season), gp))
        except sqlite3.OperationalError:
            c.execute("DROP TABLE laps")
        d.to_sql("laps", c, if_exists="append", index=False)
    return len(d)


def read(season, gp, path="data/pitwall.db"):
    with _con(path) as c:
        d = pd.read_sql("SELECT * FROM laps WHERE season=? AND gp=?", c, params=(int(season), gp))
    d["PitInTime"] = np.where(d["PitInTime"] == 1, 1.0, np.nan)
    d["PitOutTime"] = np.where(d["PitOutTime"] == 1, 1.0, np.nan)
    d["clean"] = d["clean"].astype(bool); d["pit"] = d["pit"].astype(bool)
    return d


def races(path="data/pitwall.db"):
    with _con(path) as c:
        return [tuple(r) for r in c.execute("SELECT DISTINCT season, gp FROM laps ORDER BY season, gp")]


def read_all(path="data/pitwall.db"):
    return {k: read(*k, path=path) for k in races(path)}
