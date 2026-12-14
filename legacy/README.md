# Legacy: Pit Wall strategy engine (earlier prototype)

This folder holds the earlier "Pit Wall" Bayesian strategy-engine prototype that was in the
repository before the tyre degradation project. It is kept for reference and is not used by
`tyredeg`.

Why it was retired rather than extended:

- **Fuel effect fixed at 0.035 s/lap for every track.** `tyredeg` measures race progress per lap
  from the data (driver + lap fixed effects) and checks it against 2026 fuel physics.
- **No traffic model.** `tyredeg` measures the gap to the car ahead on the road and estimates
  what following costs.
- **No weather.** `tyredeg` joins track and air temperature and rainfall to every lap.
- **Pit and stint records were trusted as-is.** In 2026 OpenF1 data, stints start on the
  in-lap and pit records carry the wrong lap number; `tyredeg` rebuilds both and
  cross-checks lap times against Jolpica.
- **Relied on FastF1 live timing.** Since FastF1 3.10 that feed needs an F1TV subscription,
  so the old code no longer loads any race without a login.

Ideas carried over: green-flag pit-loss measurement, a within-stint wear estimate (now the
cross-check in `models._within_stint_slopes`) and honest backtesting language.

## streamlit/app.py (retired December 2026)

The first interactive front end for the tyre study. Replaced by Pitwall (`pitwall/` + `web/`), which serves the
same analyses through one FastAPI + React app with a question engine, telemetry and reports. Kept for reference;
it still runs with `streamlit run legacy/streamlit/app.py` if Streamlit is installed.
