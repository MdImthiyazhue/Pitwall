"""Car telemetry for one lap: speed, throttle, brake, gear, RPM, DRS and position on track.

OpenF1 samples car data at about 3.7 Hz and position at about 3.7 Hz. Distance along the lap
comes from integrating speed (as FastF1 does). For comparing two drivers, each lap's distance is
rescaled to a common lap length so small integration differences do not shift corners.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import store
from .session import Session


def _naive(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, format="ISO8601").dt.tz_localize(None)


def lap_window(session: Session, driver_number: int, lap: int) -> tuple[pd.Timestamp, float]:
    L = session.laps
    row = L[(L["driver_number"] == driver_number) & (L["lap"] == lap)]
    if row.empty or pd.isna(row["lap_start"].iat[0]) or pd.isna(row["lap_time_s"].iat[0]):
        raise LookupError(f"No timed lap {lap} for car {driver_number}")
    return row["lap_start"].iat[0], float(row["lap_time_s"].iat[0])


def _policy(session) -> dict:
    """Telemetry follows the same freshness rule as the rest of the session's data."""
    from . import freshness
    ttl, final_after = freshness.policy(session.ref)
    return {"ttl_s": ttl, "final_after": final_after}


def lap_telemetry(session: Session, driver_number: int, lap: int) -> pd.DataFrame:
    t0, dur = lap_window(session, driver_number, lap)
    lo, hi = (t0 - pd.Timedelta(seconds=0.6)).isoformat(), (t0 + pd.Timedelta(seconds=dur + 0.6)).isoformat()
    car = pd.DataFrame(store.get("car_data", **_policy(session), session_key=session.ref.key, driver_number=driver_number,
                                 **{"date>": lo, "date<": hi}))
    if car.empty:
        raise LookupError(f"No car telemetry published for car {driver_number}, lap {lap}")
    car["date"] = _naive(car["date"])
    car = car.sort_values("date").drop_duplicates("date")
    pos = pd.DataFrame(store.get("location", **_policy(session), session_key=session.ref.key, driver_number=driver_number,
                                 **{"date>": lo, "date<": hi}))
    if len(pos):
        pos["date"] = _naive(pos["date"])
        pos = pos.sort_values("date").drop_duplicates("date")
        car = pd.merge_asof(car, pos[["date", "x", "y"]], on="date", direction="nearest",
                            tolerance=pd.Timedelta(milliseconds=400))
    else:
        car["x"], car["y"] = np.nan, np.nan
    t = (car["date"] - t0).dt.total_seconds()
    keep = (t >= -0.05) & (t <= dur + 0.05)
    car, t = car[keep].reset_index(drop=True), t[keep].reset_index(drop=True)
    v = car["speed"].astype(float).to_numpy() / 3.6
    dist = _distance_from_positions(pos, t0, dur, t.to_numpy(), v)
    if dist is None:
        # Speed integration, counting the distance covered before the first sample.
        dist = v[0] * max(t.iat[0], 0) + np.concatenate([[0.0], np.cumsum((v[1:] + v[:-1]) / 2 * np.diff(t.to_numpy()))])
    out = pd.DataFrame({
        "t": t.to_numpy(), "distance": dist, "speed": car["speed"].astype(float),
        "throttle": pd.to_numeric(car["throttle"], errors="coerce").clip(0, 100),
        "brake": (pd.to_numeric(car["brake"], errors="coerce").fillna(0) > 0).astype(int) * 100,
        "gear": pd.to_numeric(car["n_gear"], errors="coerce"), "rpm": pd.to_numeric(car["rpm"], errors="coerce"),
        "drs": pd.to_numeric(car.get("drs"), errors="coerce"), "x": car["x"], "y": car["y"],
    })
    out.attrs.update(lap=lap, lap_time=dur, driver_number=driver_number)
    return out


def _distance_from_positions(pos: pd.DataFrame, t0: pd.Timestamp, dur: float, car_t: np.ndarray,
                             car_v: np.ndarray) -> np.ndarray | None:
    """Distance along the lap at each car-data sample, from the car's X/Y track (units of 0.1 m).

    Car data and positions both arrive at ~4 Hz with gaps of up to ~1 s; integrating speed across a
    gap in a braking zone mis-measures distance, but the path between two positions does not
    depend on the gap. The few metres before the first and after the last position sample are
    extrapolated with the car's speed.
    """
    if pos is None or len(pos) < 50 or not {"x", "y", "date"} <= set(pos.columns) or pos[["x", "y"]].isna().any(axis=None):
        return None
    pt = (pos["date"] - t0).dt.total_seconds().to_numpy()
    keep = (pt >= -0.05) & (pt <= dur + 0.05)
    if keep.sum() < 50:
        return None
    pt, x, y = pt[keep], pos["x"].to_numpy(float)[keep], pos["y"].to_numpy(float)[keep]
    s = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(x), np.diff(y)) / 10.0)])
    v_first = float(np.interp(pt[0], car_t, car_v))
    s = s + v_first * max(pt[0], 0.0)
    return _interp_extrap(car_t, pt, s, car_v)


def _interp_extrap(t: np.ndarray, pt: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    out = np.interp(t, pt, s)
    before, after = t < pt[0], t > pt[-1]
    out[before] = s[0] - v[before] * (pt[0] - t[before])
    out[after] = s[-1] + v[after] * (t[after] - pt[-1])
    return np.maximum.accumulate(np.clip(out, 0, None))


def fastest_lap_number(session: Session, driver_number: int) -> int:
    L = session.laps
    L = L[(L["driver_number"] == driver_number)].dropna(subset=["lap_time_s"])
    if L.empty:
        raise LookupError(f"Car {driver_number} has no timed laps in {session.ref.label}")
    return int(L.loc[L["lap_time_s"].idxmin(), "lap"])


def align(a: pd.DataFrame, b: pd.DataFrame, n: int = 800) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    """Both laps on a common distance grid (b rescaled to a's length) and the running time delta b - a.

    Each lap is anchored at the timing line: 0 s at distance 0 and its official lap time at the finish, with the
    car's own speed carrying it over the few metres before the first and after the last 4 Hz sample.
    """
    def extended(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        d = df["distance"].to_numpy(dtype=float)
        t = pd.to_numeric(df["t"], errors="coerce").to_numpy(dtype=float)
        v = pd.to_numeric(df["speed"], errors="coerce").to_numpy(dtype=float) / 3.6
        lap = float(df.attrs.get("lap_time") or t[-1])
        d_end = d[-1] + max(v[-1], 1.0) * max(lap - t[-1], 0.0)
        return np.r_[0.0, d[d > 0], d_end], np.r_[0.0, t[d > 0], lap]

    ext_a, ext_b = extended(a), extended(b)
    length = float(ext_a[0][-1])
    grid = np.linspace(0, length, n)

    def on_grid(df: pd.DataFrame, ext) -> pd.DataFrame:
        scale = length / max(float(ext[0][-1]), 1.0)
        d = df["distance"].to_numpy() * scale
        out = {"distance": grid}
        for c in ("t", "speed", "throttle", "brake", "rpm", "x", "y"):
            if c == "t":
                out[c] = np.interp(grid, ext[0] * scale, ext[1])
                continue
            vals = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float)
            ok = np.isfinite(vals)
            out[c] = np.interp(grid, d[ok], vals[ok]) if ok.sum() > 2 else np.full(n, np.nan)
        for c in ("gear", "drs"):
            vals = pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float)
            idx = np.clip(np.searchsorted(d, grid), 0, len(d) - 1)
            out[c] = vals[idx]
        return pd.DataFrame(out)

    ga, gb = on_grid(a, ext_a), on_grid(b, ext_b)
    return ga, gb, gb["t"].to_numpy() - ga["t"].to_numpy()


def minisector_winner(ga: pd.DataFrame, gb: pd.DataFrame, n_sectors: int = 25) -> np.ndarray:
    """For each of n equal-length mini-sectors: 0 if car A was quicker through it, 1 if car B."""
    edges = np.linspace(0, len(ga) - 1, n_sectors + 1).astype(int)
    win = np.zeros(len(ga), dtype=int)
    for i in range(n_sectors):
        s, e = edges[i], edges[i + 1]
        ta = ga["t"].iat[e] - ga["t"].iat[s]
        tb = gb["t"].iat[e] - gb["t"].iat[s]
        win[s:e + 1] = 0 if ta <= tb else 1
    return win
