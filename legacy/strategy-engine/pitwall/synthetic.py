"""Synthetic race in the same schema as prepare_laps output, for tests and offline demos."""
import numpy as np
import pandas as pd
from .config import FUEL_S_PER_LAP, DEFAULT_PRIORS

TRUE = {"SOFT": 0.13, "MEDIUM": 0.085, "HARD": 0.05}


def make_race(seed=0, N=52, drivers=8, true=TRUE):
    rng = np.random.default_rng(seed); rows = []; off = DEFAULT_PRIORS["offsets"]
    for i in range(drivers):
        comp, age, stint, t, pit = ("MEDIUM" if i % 2 else "SOFT"), 0, 1, 0.0, int(rng.integers(16, 26))
        base = 90 + 0.12 * i
        for lap in range(1, N + 1):
            pit_in = lap == pit; pit_out = lap == pit + 1
            if pit_out:
                comp, age, stint = "HARD", 0, 2
            age += 1
            ft = base + off[comp] + true[comp] * age + rng.normal(0, .3) + (11 if pit_in or pit_out else 0)
            lt = ft + FUEL_S_PER_LAP * (N - lap); t += lt
            rows.append(dict(Driver=f"D{i}", LapNumber=lap, Stint=stint, Compound=comp, TyreLife=float(age), fuel_corr=ft, lap_s=lt,
                             time_s=t, PitInTime=1.0 if pit_in else np.nan, PitOutTime=1.0 if pit_out else np.nan,
                             TrackStatus="1", pit=pit_in or pit_out, clean=not (pit_in or pit_out), total_laps=N))
    df = pd.DataFrame(rows)
    df["Position"] = df.groupby("LapNumber")["time_s"].rank().astype(float)
    return df


def demo_track(n=240):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.c_[4200 * np.cos(t) + 900 * np.cos(3 * t), 2600 * np.sin(t) + 500 * np.sin(2 * t)]


def demo_cars(df, lap):
    trk = demo_track(); rows = df[df["LapNumber"] == lap]
    return [{"driver": r.Driver, "position": int(r.Position), "x": float(trk[int(((r.time_s / 92.0) % 1) * len(trk))][0]),
             "y": float(trk[int(((r.time_s / 92.0) % 1) * len(trk))][1])} for r in rows.itertuples()]


def demo_telemetry(n=140):
    d = np.linspace(0, 5300, n)
    sp = 200 + 105 * np.sin(d / 420) + 25 * np.sin(d / 130)
    return {"distance": d.tolist(), "speed": sp.tolist(), "throttle": np.clip(60 + 60 * np.sin(d / 420 + .6), 0, 100).tolist(),
            "brake": (np.sin(d / 420 + .6) < -.8).astype(int).tolist(), "gear": np.clip((sp / 40).astype(int) + 1, 1, 8).tolist(),
            "rpm": (9000 + 3000 * np.sin(d / 130)).tolist(), "drs": (np.sin(d / 900) > .85).astype(int).tolist()}


def demo_weather():
    return {"air_temp": 27.4, "track_temp": 38.9, "humidity": 41.0, "pressure": 1011.2, "wind_speed": 3.1, "wind_dir": 210, "rain": False}


def demo_compare():
    t = demo_telemetry(); sp = np.array(t["speed"]); t["speed_rival"] = (sp * (1 + 0.012 * np.sin(np.array(t["distance"]) / 500))).tolist()
    from .telemetry import delta_time
    t["delta_s"] = delta_time(t["distance"], sp, t["speed_rival"]).tolist(); return t


def demo_feed(lap):
    base = [(1, None, "GREEN LIGHT - PIT EXIT OPEN"), (7, "YELLOW", "YELLOW IN TRACK SECTOR 6"), (11, "CLEAR", "CLEAR IN TRACK SECTOR 6"),
            (16, None, "CAR 4 (D3) TIME 1:32.115 DELETED - TRACK LIMITS"), (22, None, "FIA STEWARDS: INCIDENT INVOLVING CARS 5 AND 6 NOTED")]
    return [{"lap": l, "flag": f, "message": m} for l, f, m in base if l <= lap][-8:]
