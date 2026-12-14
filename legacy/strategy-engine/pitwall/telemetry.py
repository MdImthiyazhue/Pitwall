"""Real FastF1 telemetry, car positions and weather for the dashboard panels."""
from functools import lru_cache
import numpy as np
import pandas as pd


@lru_cache(maxsize=3)
def load_full(year, gp):
    import fastf1
    from .data import enable_cache
    enable_cache()
    s = fastf1.get_session(year, gp, "R")
    s.load(laps=True, telemetry=True, weather=True, messages=True)
    return s


def track_outline(s, step=4):
    p = s.laps.pick_fastest().get_pos_data()
    return [[float(x), float(y)] for x, y in zip(p["X"].values[::step], p["Y"].values[::step])]


def car_positions(s, lap, pos_of):
    out = []
    for _, r in s.laps[s.laps["LapNumber"] == lap].iterrows():
        pd_ = s.pos_data.get(r["DriverNumber"])
        if pd_ is None or pd.isna(r["Time"]):
            continue
        i = (pd_["SessionTime"] - r["Time"]).abs().values.argmin()
        out.append({"driver": r["Driver"], "position": int(pos_of.get(r["Driver"], 0)), "x": float(pd_["X"].iloc[i]), "y": float(pd_["Y"].iloc[i])})
    return out


def lap_telemetry(s, driver, lap, step=3):
    row = s.laps[(s.laps["Driver"] == driver) & (s.laps["LapNumber"] == lap)].iloc[0]
    t = row.get_telemetry().add_distance().iloc[::step]
    return {"distance": t["Distance"].tolist(), "speed": t["Speed"].tolist(), "throttle": t["Throttle"].tolist(),
            "brake": t["Brake"].astype(int).tolist(), "gear": t["nGear"].tolist(), "rpm": t["RPM"].tolist(), "drs": (t["DRS"] >= 10).astype(int).tolist()}


def weather_at(s, session_time_s):
    w = s.weather_data
    r = w.iloc[(w["Time"].dt.total_seconds() - session_time_s).abs().values.argmin()]
    return {"air_temp": float(r["AirTemp"]), "track_temp": float(r["TrackTemp"]), "humidity": float(r["Humidity"]),
            "pressure": float(r["Pressure"]), "wind_speed": float(r["WindSpeed"]), "wind_dir": float(r["WindDirection"]), "rain": bool(r["Rainfall"])}


def delta_time(dist, v1, v2):
    """Cumulative time difference t1 - t2 (s) along the lap from two speed traces (km/h). Positive = driver 1 is behind."""
    d = np.asarray(dist, float); a = np.maximum(np.asarray(v1, float) / 3.6, 1.0); b = np.maximum(np.asarray(v2, float) / 3.6, 1.0)
    dd = np.diff(d, prepend=d[0])
    return np.cumsum(dd * (1 / a - 1 / b))


def compare(s, d1, d2, lap, step=3):
    def tr(drv):
        row = s.laps[(s.laps["Driver"] == drv) & (s.laps["LapNumber"] == lap)].iloc[0]
        return row.get_telemetry().add_distance()
    a, b = tr(d1), tr(d2)
    grid = np.linspace(0, min(a["Distance"].max(), b["Distance"].max()), 160)
    f = lambda t, c: np.interp(grid, t["Distance"].values, t[c].values)
    v1, v2 = f(a, "Speed"), f(b, "Speed")
    return {"distance": grid.tolist(), "speed": v1.tolist(), "speed_rival": v2.tolist(), "throttle": f(a, "Throttle").tolist(),
            "brake": (f(a, "Brake") > 0.5).astype(int).tolist(), "gear": f(a, "nGear").tolist(), "rpm": f(a, "RPM").tolist(),
            "delta_s": delta_time(grid, v1, v2).tolist()}


def race_feed(s, lap, k=8):
    m = s.race_control_messages
    m = m[m["Lap"].fillna(0) <= lap].tail(k)
    return [{"lap": int(r["Lap"]) if pd.notna(r["Lap"]) else None, "flag": r.get("Flag"), "message": str(r["Message"])} for _, r in m.iterrows()]
