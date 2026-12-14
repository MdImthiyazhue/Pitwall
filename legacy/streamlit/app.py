"""Tyre strategy debrief: one app for a single race and for the whole season.

    streamlit run app.py

The HTML reports in reports/ are exports of the same analysis, for sharing with people who
don't run Python; the app can produce one for any race and driver.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from tyredeg import plots
from tyredeg.analysis import analyse, explain, race_context
from tyredeg.config import REPORT_DIR
from tyredeg.report import LIMITATIONS, build_report, methods_notes, scorecard
from tyredeg.season_report import build_season_report, fig_circuit_bars, fig_wear_by_circuit, season_summary
from tyredeg.sources.fastf1_source import schedule

st.set_page_config(page_title="Tyre strategy debrief", page_icon="🏁", layout="wide")
st.markdown("""<style>.block-container{padding-top:1.6rem;max-width:1250px}
[data-testid="stMetricValue"]{font-size:1.5rem}</style>""", unsafe_allow_html=True)
WIDE = {"use_container_width": True}


@st.cache_data(show_spinner=False)
def _schedule(year: int) -> pd.DataFrame:
    s = schedule(year)
    return s[s["date"] < pd.Timestamp.now(tz="UTC").tz_localize(None)]


@st.cache_resource(show_spinner="Loading timing data and fitting the race model…")
def _analysis(year: int, rnd: int, source: str):
    return analyse(year, rnd, source=source)


@st.cache_data(show_spinner="Scoring every driver's strategy…")
def _scorecard(year: int, rnd: int, source: str) -> pd.DataFrame:
    return scorecard(_analysis(year, rnd, source))


def _season_files(year: int) -> tuple[Path, Path]:
    return REPORT_DIR / f"season_{year}_races.csv", REPORT_DIR / f"season_{year}_scorecards.csv"


with st.sidebar:
    view = st.radio("View", ["Race debrief", "Season overview"], horizontal=True)
    year = st.selectbox("Season", [2026, 2025, 2024], index=0)


# --------------------------------------------------------------------------- season
def season_view(year: int) -> None:
    races_csv, cards_csv = _season_files(year)
    if not races_csv.exists():
        st.title(f"{year} season")
        st.info(f"No season run yet for {year}. Analysing every race takes a while (about a minute per race, "
                f"most of it the first download), so it runs from the command line:\n\n"
                f"`python -m tyredeg season {year}`\n\nThen reload this page.")
        return
    races, cards = pd.read_csv(races_csv), pd.read_csv(cards_csv)
    S = season_summary(races, cards)
    st.title(f"{year} season: tyre wear and strategy cost across every race")
    st.caption("One race model per event (driver + lap fixed effects). Compound names are relative: each "
               "weekend's soft/medium/hard are three of Pirelli's C1-C5, chosen per track.")
    k = S["kpis"]
    for row in (k[:4], k[4:]):
        cols = st.columns(4)
        for col, (v, label) in zip(cols, row):
            col.metric(label, v)
    t1, t2, t3, t4 = st.tabs(["Wear by circuit", "Pit loss and traffic", "Costliest strategy calls", "Every race"])
    with t1:
        st.plotly_chart(fig_wear_by_circuit(S["dry"]), **WIDE)
        st.plotly_chart(S["temp_fig"], **WIDE)
        st.markdown("\n".join(f"- {n}" for n in S["temp_notes"]))
    with t2:
        c1, c2 = st.columns(2)
        c1.plotly_chart(fig_circuit_bars(S["races"], "green_pit_loss_s", "Pit stop cost by circuit",
                                         "Seconds lost to cars staying out (green flag)", plots.NEUTRAL), **WIDE)
        c2.plotly_chart(fig_circuit_bars(S["races"], "traffic_close_s", "Cost of following within 1 s",
                                         "s/lap vs clear air", "#e76624"), **WIDE)
    with t3:
        st.caption("Top-10 finishers. Largest of: pit-timing cost on tyre wear alone, and the time the field's "
                   "most common plan would have saved. Open the race in 'Race debrief' to see why.")
        st.dataframe(S["worst"].round(1), hide_index=True, **WIDE)
    with t4:
        st.dataframe(S["race_table"].round(3), hide_index=True, **WIDE)
    if st.button("Export season page as HTML"):
        path = build_season_report(year, races, cards, Path(tempfile.mkdtemp()))
        st.download_button("Download season HTML", path.read_bytes(), file_name=path.name, mime="text/html")


# --------------------------------------------------------------------------- race
def race_view(year: int) -> None:
    sched = _schedule(year)
    with st.sidebar:
        labels = [f"R{r.round:02d} · {r.event}" for r in sched.itertuples()]
        pick = st.selectbox("Grand Prix", labels, index=0)
        rnd = int(sched.iloc[labels.index(pick)]["round"])
        source = st.radio("Data source", ["auto", "openf1", "fastf1"], horizontal=True,
                          help="FastF1 live timing needs an F1TV login (F1_USERNAME / F1_PASSWORD). "
                               "'auto' falls back to OpenF1, which carries the same F1 timing feed.")

    a = _analysis(year, rnd, source)
    order = a.finishing_order()
    with st.sidebar:
        st.header("Driver")
        driver = st.selectbox("Explain", order, index=min(4, len(order) - 1))
        others = [d for d in order if d != driver]
        ref_default = order[order.index(driver) - 1] if order.index(driver) else others[0]
        reference = st.selectbox("Compare with", others, index=others.index(ref_default))

    st.title(f"{a.race.label}: why did tyre strategy cost {driver} time?")
    ctx = race_context(a)
    st.caption(" · ".join(ctx[:1] + [a.fuel.note]))
    for line in ctx:
        if line.startswith("Caution"):
            st.warning(line)

    m = a.model
    cols = st.columns(5)
    for col, c in zip(cols, ("SOFT", "MEDIUM", "HARD")):
        if c in m.slopes:
            col.metric(f"{c.title()} wear", f"{m.slopes[c][0]:+.3f} s/lap", f"±{1.645 * m.slopes[c][1]:.3f} (90%)",
                       delta_color="off")
    green = a.stops.attrs.get("green_median_loss_s", np.nan) if len(a.stops) else np.nan
    cols[3].metric("Green-flag pit loss", f"{green:.1f} s",
                   help=a.stops.attrs.get("green_loss_note") if len(a.stops) else None)
    if "close" in m.traffic:
        cols[4].metric("Running within 1 s", f"{m.traffic['close'][0]:+.2f} s/lap")

    e = explain(a, driver, reference)
    tabs = st.tabs(["The answer", "Tyre ageing", "Fuel, traffic, weather", "Strategies", "Scorecard", "Data & method"])
    with tabs[0]:
        st.markdown("\n".join(f"- {x}" for x in e["lines"]))
        st.plotly_chart(plots.fig_gap_waterfall(e), **WIDE)
        st.plotly_chart(plots.fig_pit_window(e), **WIDE)
        cf = e["counterfactual"]
        with st.expander("Assumptions behind the strategy comparison"):
            st.markdown("\n".join(f"- {n}" for n in cf.notes))
            if len(cf.table):
                st.dataframe(cf.table.head(15)[["plan", "stops", "time_s", "time_green_s", "delta_s"]]
                             .rename(columns={"time_s": "modelled s (real VSC/SC)", "time_green_s": "modelled s (all green)",
                                              "delta_s": "vs best (s)"}), hide_index=True)
    with tabs[1]:
        st.plotly_chart(plots.fig_field_degradation(a), **WIDE)
        st.plotly_chart(plots.fig_compound_comparison(a), **WIDE)
        st.plotly_chart(plots.fig_driver_stints(a, [driver] + others), **WIDE)
        st.dataframe(a.compounds.round(3), hide_index=True)
    with tabs[2]:
        st.plotly_chart(plots.fig_race_progress(a), **WIDE)
        c1, c2 = st.columns(2)
        c1.plotly_chart(plots.fig_traffic(a), **WIDE)
        c2.plotly_chart(plots.fig_track_temperature(a), **WIDE)
        c1.plotly_chart(plots.fig_fuel_sensitivity(a), **WIDE)
        c2.plotly_chart(plots.fig_exclusions(a), **WIDE)
    with tabs[3]:
        st.plotly_chart(plots.fig_strategy_timeline(a), **WIDE)
        st.plotly_chart(plots.fig_race_history(a, list(dict.fromkeys([driver, reference, order[0]]))), **WIDE)
        st.plotly_chart(plots.fig_stop_losses(a), **WIDE)
        if len(a.stops):
            st.caption(a.stops.attrs.get("green_loss_note", ""))
            st.dataframe(a.stops.round(2), hide_index=True)
    with tabs[4]:
        st.caption("Timing cost: best pit laps for the same compounds, judged on tyre wear alone. "
                   "vs field's plan: positive = the plan most cars ran would have been faster for this car. "
                   "vs optimum: an upper bound; it ignores track position and which sets were left.")
        st.dataframe(_scorecard(year, rnd, source).round(2), hide_index=True, **WIDE)
    with tabs[5]:
        st.subheader("Race context and data quality")
        st.markdown("\n".join(f"- {x}" for x in ctx[1:]))
        st.subheader("How each number is produced")
        st.markdown("\n".join(f"- **{k}**: {v}" for k, v in methods_notes(a)))
        st.subheader("What this cannot see")
        st.markdown("\n".join(f"- {x}" for x in LIMITATIONS))

    with st.sidebar:
        st.divider()
        st.caption("Share this debrief with someone who doesn't run Python:")
        if st.button("Export HTML report"):
            with st.spinner("Building the report…"):
                path = build_report(a, driver, Path(tempfile.mkdtemp()))
            st.download_button("Download report", path.read_bytes(), file_name=path.name, mime="text/html")


if view == "Season overview":
    season_view(year)
else:
    race_view(year)
