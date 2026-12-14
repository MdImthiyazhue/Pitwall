"""A synthetic race with known ground truth, for tests and an offline demo.

Lap time = base pace + fuel/track progress + compound offset + wear x tyre age
           + traffic penalty + pit-lane time on in/out laps + VSC slowdown + noise.
Because every term is known, tests can check that the models recover them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .schema import RaceData, conform_laps


@dataclass
class Truth:
    slopes: dict = field(default_factory=lambda: {"SOFT": 0.080, "MEDIUM": 0.050, "HARD": 0.030})
    offsets: dict = field(default_factory=lambda: {"SOFT": -0.50, "MEDIUM": 0.0, "HARD": 0.40})
    progress_s_per_lap: float = 0.06
    close_penalty: float = 0.40
    pit_lane_s: float = 21.0
    vsc_laps: tuple = (30, 31, 32)
    vsc_slowdown_s: float = 25.0
    noise_s: float = 0.15


def make_race(n_drivers: int = 20, total_laps: int = 55, seed: int = 3, truth: Truth | None = None) -> tuple[RaceData, Truth]:
    t = truth or Truth()
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp("2026-06-01 13:00:00")
    plans = [("MEDIUM", "HARD"), ("HARD", "MEDIUM"), ("SOFT", "HARD"), ("MEDIUM", "HARD", "SOFT")]
    rows, pits = [], []
    clock = {}
    for i in range(n_drivers):
        code = f"D{i:02d}"
        base = 90.0 + 0.08 * i + rng.normal(0, 0.05)
        plan = plans[i % len(plans)]
        if len(plan) == 2:
            stops = [int(rng.integers(16, 30))]
        else:
            stops = sorted(rng.choice(np.arange(14, 42), 2, replace=False).tolist())
        bounds = [0] + stops + [total_laps]
        clock[code] = t0 + pd.Timedelta(seconds=0.25 * i)
        for s, comp in enumerate(plan, 1):
            for lap in range(bounds[s - 1] + 1, bounds[s] + 1):
                age = lap - bounds[s - 1]
                close = rng.random() < 0.25
                lt = (base + t.progress_s_per_lap * (total_laps - lap) + t.offsets[comp] + t.slopes[comp] * (age - 1)
                      + (t.close_penalty if close else 0.0) + rng.normal(0, t.noise_s))
                if lap == 1:
                    lt += 4.0
                pit_in = lap == bounds[s] and lap != total_laps
                pit_out = lap == bounds[s - 1] + 1 and s > 1
                if pit_in:
                    lt += t.pit_lane_s / 2
                if pit_out:
                    lt += t.pit_lane_s / 2 + 1.0
                if lap in t.vsc_laps:
                    lt += t.vsc_slowdown_s
                    if pit_in or pit_out:
                        # the pit lane is not slowed by a VSC, so a stop then loses ~40% less to the field
                        lt -= 0.4 * t.pit_lane_s / 2
                start = clock[code]
                clock[code] = start + pd.Timedelta(seconds=lt)
                rows.append(dict(driver=code, driver_number=i + 1, team=f"Team {i // 2}", team_colour="#338ced",
                                 lap=lap, lap_start=start, lap_end=clock[code], lap_time_s=lt, pit_in=pit_in,
                                 pit_out=pit_out, stint=s, compound=comp, tyre_age=age, fresh_tyre=True,
                                 position=pd.NA, deleted=False, _close=close))
                if pit_in:
                    pits.append(dict(driver_number=i + 1, lap=lap, pit_lane_s=t.pit_lane_s, stop_s=2.5, date=clock[code]))
    laps = conform_laps(pd.DataFrame(rows))
    # Positions at each lap end from elapsed time.
    laps["position"] = laps.groupby("lap")["lap_end"].rank(method="first").astype("Int64")
    lead = laps[laps["position"] == 1].set_index("lap")
    vsc_start = lead.loc[t.vsc_laps[0], "lap_start"]
    vsc_end = lead.loc[t.vsc_laps[-1], "lap_end"] + pd.Timedelta(seconds=60)
    rc = pd.DataFrame([
        dict(date=vsc_start - pd.Timedelta(seconds=1), lap=t.vsc_laps[0], category="SafetyCar", flag=None, scope="Track",
             sector=np.nan, driver_number=np.nan, message="VIRTUAL SAFETY CAR DEPLOYED"),
        dict(date=vsc_end - pd.Timedelta(seconds=20), lap=t.vsc_laps[-1], category="SafetyCar", flag=None, scope="Track",
             sector=np.nan, driver_number=np.nan, message="VIRTUAL SAFETY CAR ENDING"),
    ])
    span = pd.date_range(t0, laps["lap_end"].max(), freq="60s")
    weather = pd.DataFrame({"date": span, "air_temp_c": 24.0, "track_temp_c": np.linspace(40, 36, len(span)),
                            "humidity": 50.0, "rainfall": 0.0, "wind_speed": 2.0})
    results = (laps[laps["lap"] == total_laps].sort_values("lap_end")
               .assign(position=lambda x: np.arange(1, len(x) + 1), status="Finished")[["driver", "driver_number", "team", "position", "status"]])
    race = RaceData(year=2026, event="Synthetic Grand Prix", round=99, total_laps=total_laps, source="synthetic",
                    laps=laps, race_control=rc, weather=weather, pits=pd.DataFrame(pits), results=results.reset_index(drop=True))
    return race, t
