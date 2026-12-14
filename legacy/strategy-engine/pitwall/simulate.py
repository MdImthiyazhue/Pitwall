"""Monte Carlo evaluation of every pit plan, scored against a rival."""
import numpy as np
import pandas as pd
from .config import COMPOUNDS, NEXT_COMPOUND, SC_PIT_FACTOR


def _stint(off, d, a0, k):
    """Time added by k laps starting at tyre age a0: offset plus linear wear."""
    k = np.maximum(k, 0)
    return k * off + d * (k * a0 + k * (k + 1) / 2)


def evaluate(model, offsets, pit_loss, N, L, car, rival, gap, rival_stop_in, p_sc, n=4000, seed=1):
    """car/rival: dict(compound, age, base, used, stops). gap > 0 means the car is behind the rival."""
    rng = np.random.default_rng(seed)
    left = N - L
    d = {c: model.sample(c, n, rng) for c in COMPOUNDS}
    sc = np.where(rng.random(n) < p_sc, rng.integers(L + 1, N + 1, n), -99)
    cost = lambda lap: np.where((lap >= sc) & (lap <= sc + 3), SC_PIT_FACTOR * pit_loss, pit_loss)
    rc = rival["compound"]
    if rival_stop_in:
        rl, nx = L + rival_stop_in, NEXT_COMPOUND[rc]
        t_r = (rival["base"] * left + _stint(offsets[rc], d[rc], rival["age"], rl - 1 - L)
               + _stint(offsets[nx], d[nx], 0, N - rl + 1) + cost(rl))
    else:
        t_r = rival["base"] * left + _stint(offsets[rc], d[rc], rival["age"], left)
    cc, plans, T = car["compound"], [], []
    if car["stops"] < 2:
        for c in COMPOUNDS:
            if c == cc and len(car["used"]) < 2:
                continue
            for p in range(L + 1, N - 4):
                t = (car["base"] * left + _stint(offsets[cc], d[cc], car["age"], p - 1 - L)
                     + _stint(offsets[c], d[c], 0, N - p + 1) + cost(p))
                plans.append((p, c)); T.append(t)
    if len(car["used"]) >= 2:
        plans.append((None, cc)); T.append(car["base"] * left + _stint(offsets[cc], d[cc], car["age"], left))
    if not T:
        return pd.DataFrame()
    M = np.vstack(T)
    wins = np.bincount(M.argmin(0), minlength=len(T)) / n
    out = pd.DataFrame({
        "pit_lap": [p for p, _ in plans], "compound": [c for _, c in plans],
        "mean_s": M.mean(1), "sd_s": M.std(1),
        "p_beat": ((M - t_r) < -gap).mean(1), "p_best": wins})
    out["delta_best_s"] = out["mean_s"] - out["mean_s"].min()
    return out
