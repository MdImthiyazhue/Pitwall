# Pit Wall: Bayesian Race Strategy Engine (FastF1)

Decision-support tool that, at any lap of a real race, rebuilds the state **using only data available at that lap**, learns tyre wear with a Bayesian update, and ranks every legal pit plan by Monte Carlo against the car ahead.

## How it works
1. **Data** (`data.py`): FastF1 race laps → fuel-corrected times, clean-lap flag (green flag, no pit laps, outliers removed), measured pit loss.
2. **Priors** (`priors.py`): per-race pooled regression (driver + lap number + compound + compound×tyre age) → wear slope and compound offset per compound; mean and between-race spread across past races become the priors.
3. **Bayesian wear model** (`model.py`): normal–normal update of each compound's slope from within-stint centred regressions (so each stint's unknown base pace drops out). Works for any new-regulation car: priors are widened by the cross-race spread and the posterior tightens as stints arrive.
4. **Monte Carlo** (`simulate.py`): 4,000 sampled races per lap; random safety car (cuts pit loss), legal-strategy rule (two compounds), rival with an expected stop. Outputs P(beat rival), mean time, risk.
5. **Service/API/UI**: FastAPI + dashboard.

## Dashboard (four panels + strategy brain)
Circuit and car map, live telemetry with weather, race board, tyre details, and above them the **strategy brain** (`scenarios.py`). At every lap it enumerates the worlds that can happen this lap (nothing, safety car, VSC, red flag) crossed with the rival's reaction (pits now / stays out), samples tyre wear and a possible later safety car inside each, and scores *Pit now* vs *Stay out* by chance of finishing ahead and expected margin. It shows the most probable world first, then sudden events ranked by probability x impact, plus a pit-lap planning window. Auto-play re-runs it every lap. Tick **Demo data** to use the dashboard offline.

## What was learned from the reference repositories
I could not open the GitHub pages directly (link rate-limits), so this is based on each repo's published description, not its code. No code was copied.
- **f1db / Ergast SQL projects / warehouse and Databricks projects:** structured, queryable history. Added `warehouse.py` (SQLite ETL) plus `sql/team_performance.sql`. Priors, ML and backtests now read local tables.
- **racecraft-index (OpenF1 + SQLite features):** a transparent per-driver index. Added `driver_index.py` (pace delta, tyre-wear ratio, places gained). The wear ratio scales each car's sampled wear in the scenario engine.
- **OpenF1 API:** added `openf1.py`, which maps OpenF1 laps, stints, pits and race control into the same schema, so the engine runs on live or historical data from either source.
- **2026 predictions (FastF1 + XGBoost):** added `rival_model.py`, a gradient-boosted classifier trained on real races that predicts whether a rival pits next lap given tyre age, compound, stops, race phase and SC/VSC/red. It replaces the hand-tuned heuristic.
- **Telemetry dashboard / PITWALL / race replay:** lap comparison against the rival with a cumulative time-delta trace, plus lap-by-lap replay (Auto-play).
- **Race-weekend dashboard:** race-control feed (flags, SC, investigations) and gap-history chart.

## Run
```bash
pip install -r requirements.txt
python -m pytest -q                       # unit tests, no network needed
python -m pitwall.cli demo                # offline smoke test on a synthetic race
python -m pitwall.cli priors 2025:Bahrain 2025:Spain 2025:Monaco 2025:Silverstone 2025:Monza
uvicorn pitwall.api:app --reload          # open http://127.0.0.1:8000
python -m pitwall.cli ingest 2025:Bahrain 2025:Spain 2025:Monaco 2025:Silverstone 2025:Monza   # or --source openf1
python -m pitwall.cli train && python -m pitwall.cli index
python -m pitwall.cli backtest 2025:Hungary 2025:Belgium 2025:Netherlands
```
First load of each race downloads data into `cache/`. Use priors from earlier races and backtest on later ones; never evaluate on races used to build the priors.

## Backtests (real races)
- **Forecast backtest:** predict the remainder of each stint from its first 5 laps. Compare Bayesian vs prior-only vs plain OLS vs flat, by MAE (seconds). This is the clean, defensible result.
- **Decision backtest:** 5 laps before each real first stop, compare the model's best plan to the team's. Gains are *model-estimated*, not observed, since the counterfactual race can't be replayed.

## Known limitations
No traffic model, rival stop assumed from typical stint length, at most one more stop is planned, fuel effect is a constant, weather/track temperature not modelled, no energy-deployment data (needs telemetry). Say these in interviews.

## Resume wording (fill in after you run it)
"Built a Bayesian tyre-degradation and Monte Carlo strategy engine on FastF1 data; stint forecasts improved MAE by X% over prior-only across N races (2025); FastAPI + dashboard."
