"""Tyre degradation and strategy cost, from the tyredeg engine (fuel-, traffic- and SC-corrected models)."""
from __future__ import annotations

import re
import threading

import numpy as np
import plotly.graph_objects as go

from .. import blocks as B
from ..charts import FONT, GRID, AXIS, MUTED, TEXT
from ..data import catalog
from ..data.catalog import SessionRef


_locks: dict[tuple, threading.Lock] = {}
_locks_guard = threading.Lock()


_models: dict[tuple[int, int], tuple[object, float]] = {}


def _compute(year: int, rnd: int):
    """The race's tyre and strategy model, cached on disk: computing it takes seconds, loading it milliseconds.

    While the race is still settling (results can change after the flag) the model is rebuilt from fresh data
    every freshness.RECHECK_S; once settled it is rebuilt one final time and then kept.
    """
    import pickle
    import time
    from tyredeg.analysis import analyse
    from ..config import SETTINGS
    from ..data import freshness
    ref = catalog.find(year, rnd, "Race")
    held = _models.get((year, rnd))
    if held and freshness.is_current(held[1], ref):
        return held[0]
    path = SETTINGS.data_dir / "models" / f"race_{year}_{rnd:02d}_v2.pkl"
    if path.exists() and freshness.is_current(path.stat().st_mtime, ref):
        try:
            a = pickle.loads(path.read_bytes())
            _models[(year, rnd)] = (a, path.stat().st_mtime)
            return a
        except Exception:  # noqa: BLE001 - stale or incompatible: recompute
            pass
    # Data older than this may predate a change to the race: fetch it again.
    refresh_before = freshness.settles_at(ref) if freshness.settled(ref) else time.time() - freshness.RECHECK_S
    a = analyse(year, rnd, sensitivity=False, refresh_before=refresh_before)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pickle.dumps(a))
    except Exception:  # noqa: BLE001
        pass
    _models[(year, rnd)] = (a, time.time())
    return a


def _saved(ref: SessionRef, what: str, build):
    """A result that takes seconds to work out, kept on disk under the same freshness rule as the race model."""
    import pickle
    from ..config import SETTINGS
    from ..data import freshness
    path = SETTINGS.data_dir / "models" / f"{what}_{ref.year}_{ref.round:02d}_v2.pkl"
    with _locks_guard:
        lock = _locks.setdefault((ref.year, ref.round, what), threading.Lock())
    with lock:                                            # built once even when several requests arrive together
        if path.exists() and freshness.is_current(path.stat().st_mtime, ref):
            try:
                return pickle.loads(path.read_bytes())
            except Exception:  # noqa: BLE001 - stale or incompatible: build it again
                pass
        out = build()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pickle.dumps(out))
        except OSError:
            pass
        return out


def _analysis(year: int, rnd: int):
    # One computation per race even when several requests arrive together.
    with _locks_guard:
        lock = _locks.setdefault((year, rnd), threading.Lock())
    with lock:
        return _compute(year, rnd)


def analysis_for(ref: SessionRef):
    if ref.name != "Race":
        raise LookupError("Tyre-degradation modelling is available for Grand Prix races (not sprints or practice).")
    return _analysis(ref.year, ref.round)


def _restyle(fig: go.Figure) -> tuple[go.Figure, str | None, str | None]:
    """tyredeg figures carry their own title; move it into the block header and match the app theme."""
    raw = fig.layout.title.text or ""
    parts = re.split(r"<br>", raw)
    title = re.sub("<[^>]+>", "", parts[0]).strip() or None
    sub = re.sub("<[^>]+>", "", parts[1]).strip() if len(parts) > 1 else None
    fig.update_layout(title=None, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family=FONT, color=TEXT), margin=dict(l=60, r=20, t=40 if fig.layout.updatemenus else 16, b=70))
    fig.update_xaxes(gridcolor=GRID, linecolor=AXIS, zerolinecolor=AXIS, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, linecolor=AXIS, zerolinecolor=AXIS, tickfont=dict(color=MUTED))
    return fig, title, sub


def _chart(fig: go.Figure) -> dict:
    fig, title, sub = _restyle(fig)
    return B.chart(fig, title, sub)


def degradation(ref: SessionRef, drivers: list[str] | None = None, **_) -> list[dict]:
    from tyredeg import plots
    a = analysis_for(ref)
    m = a.model
    lines = []
    for c in ("SOFT", "MEDIUM", "HARD"):
        if c in m.slopes:
            s, se = m.slopes[c]
            lines.append(f"**{c.title()}**: {s:+.3f} s per lap of age (90% CI {s - 1.645 * se:+.3f} to {s + 1.645 * se:+.3f})")
    txt = ("Tyre wear after removing fuel burn, track evolution, traffic, safety cars and pit laps:\n\n- " + "\n- ".join(lines)
           + f"\n\nFuel burn and track grip made the cars {a.fuel.s_per_lap:.3f} s/lap faster as the race went on, "
             "which hides wear in raw lap times.")
    if "close" in m.traffic:
        txt += f" Following within 1 s cost {m.traffic['close'][0]:+.2f} s/lap."
    wet = float(a.laps["wet"].mean())
    blocks = [B.text(txt)]
    if wet > 0.2:
        blocks.append(B.notice(f"{wet:.0%} of laps were wet: on a drying track, wear and track evolution cannot be separated.", "warning"))
    blocks += [_chart(plots.fig_field_degradation(a)), _chart(plots.fig_compound_comparison(a))]
    order = a.finishing_order()
    pick = [d for d in (drivers or []) if d in order] or order[:1]
    blocks.append(_chart(plots.fig_driver_stints(a, pick + [d for d in order if d not in pick])))
    st = a.stints
    if drivers and "slope" in st:
        s = st[st["driver"].isin(pick)].dropna(subset=["slope"])
        if len(s):
            blocks.append(B.table(s[["driver", "stint", "compound", "lap_from", "lap_to", "slope", "slope_lo", "slope_hi", "share_in_traffic"]]
                                  .rename(columns={"driver": "Driver", "stint": "Stint", "compound": "Tyre", "lap_from": "From", "lap_to": "To",
                                                   "slope": "Wear s/lap", "slope_lo": "90% low", "slope_hi": "90% high", "share_in_traffic": "In traffic"}),
                                  "Stint wear", formats={"Wear s/lap": "{:+.3f}", "90% low": "{:+.3f}", "90% high": "{:+.3f}", "In traffic": "{:.0%}"}))
    return blocks


def strategy_cost(ref: SessionRef, drivers: list[str] | None = None, **_) -> list[dict]:
    from tyredeg import plots
    from tyredeg.analysis import default_reference, explain
    a = analysis_for(ref)
    order = a.finishing_order()
    drivers = [d for d in (drivers or []) if d in order]
    driver = drivers[0] if drivers else order[min(3, len(order) - 1)]
    reference = drivers[1] if len(drivers) > 1 else default_reference(a, driver)
    e = explain(a, driver, reference)
    blocks = [B.text("\n".join(f"- {x}" for x in e["lines"])), _chart(plots.fig_gap_waterfall(e))]
    cf = e["counterfactual"]
    if len(cf.table):
        blocks.append(_chart(plots.fig_pit_window(e)))
    blocks.append(B.notice("Strategy alternatives are modelled from the race's own tyre and pit-loss estimates; they ignore track "
                           "position after a stop and which tyre sets were left, so treat the optimum as an upper bound."))
    return blocks


def pit_losses(ref: SessionRef, **_) -> list[dict]:
    from tyredeg import plots
    a = analysis_for(ref)
    s = a.stops
    if s.empty:
        return [B.notice("No pit stops could be measured.", "warning")]
    green = s.attrs.get("green_median_loss_s", np.nan)
    txt = (f"A green-flag stop cost about **{green:.1f} s** against cars that stayed out. "
           + s.attrs.get("green_loss_note", ""))
    cheap = s[s["status"].isin(["VSC", "SC", "Red"])]
    if len(cheap):
        best = cheap.sort_values("loss_s").iloc[0]
        txt += f" Cheapest neutralised stop: {best['driver']} on lap {int(best['in_lap'])} under {best['status']} ({best['loss_s']:.1f} s)."
    tab = s[["driver", "in_lap", "status", "from_compound", "to_compound", "pit_lane_s", "stationary_s", "loss_s"]].rename(columns={
        "driver": "Driver", "in_lap": "Lap", "status": "Conditions", "from_compound": "From", "to_compound": "To",
        "pit_lane_s": "Pit lane (s)", "stationary_s": "Stationary (s)", "loss_s": "Time lost (s)"})
    return [B.text(txt), _chart(plots.fig_stop_losses(a)),
            B.table(tab, "Every stop", formats={"Pit lane (s)": "{:.1f}", "Stationary (s)": "{:.1f}", "Time lost (s)": "{:.1f}"}, max_rows=60)]


def confounders(ref: SessionRef, **_) -> list[dict]:
    from tyredeg import plots
    a = analysis_for(ref)
    m = a.model
    txt = (f"Why a slow lap is not automatically tyre wear, measured for this race: fuel burn and track evolution "
           f"{a.fuel.s_per_lap:+.3f} s/lap; "
           + (f"following within 1 s {m.traffic['close'][0]:+.2f} s/lap; " if "close" in m.traffic else "")
           + f"{int(a.laps['clean'].sum())} of {len(a.laps)} laps were clean enough to model wear.")
    return [B.text(txt), _chart(plots.fig_race_progress(a)), _chart(plots.fig_traffic(a)),
            _chart(plots.fig_track_temperature(a)), _chart(plots.fig_exclusions(a))]


def scorecard(ref: SessionRef, **_) -> list[dict]:
    from tyredeg.report import scorecard as sc
    s = _saved(ref, "scorecard", lambda: sc(analysis_for(ref)))
    if s.empty or "plan" not in s:
        return [B.notice("No strategy scorecard could be built for this race.", "warning")]
    worst = s.dropna(subset=["timing_cost_tyres_s"]).sort_values("timing_cost_tyres_s", ascending=False)
    txt = ("For every finisher: how much time better pit-stop timing (same tyres) or the field's most common plan would have saved. "
           + (f"Biggest timing cost: **{worst['driver'].iat[0]}** ({worst['timing_cost_tyres_s'].iat[0]:.1f} s)." if len(worst) else ""))
    tab = s[["pos", "driver", "team", "plan", "timing_cost_tyres_s", "timing_cost_hindsight_s", "field_plan", "vs_field_plan_s"]].rename(columns={
        "pos": "Pos", "driver": "Driver", "team": "Team", "plan": "Plan run", "timing_cost_tyres_s": "Timing cost (s)",
        "timing_cost_hindsight_s": "With SC hindsight (s)", "field_plan": "Field's plan", "vs_field_plan_s": "vs field plan (s)"})
    return [B.text(txt), B.table(tab, "Strategy scorecard", formats={"Timing cost (s)": "{:.1f}", "With SC hindsight (s)": "{:.1f}",
                                                                      "vs field plan (s)": "{:+.1f}"}, max_rows=30)]

