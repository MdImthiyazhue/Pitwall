# The tyre-strategy engine (`tyredeg`)

Pitwall grew out of a study of one question: *why did a tyre strategy cost a driver time?* Slower
laps do not prove tyre degradation: fuel burn, track evolution, traffic, safety cars and weather
all change lap times too. `tyredeg` separates them. Its method and its findings across all 23 races
of 2026 are below. `python -m tyredeg season 2026` reruns the study and feeds the Season page's
tyre view.

## Data: FastF1, OpenF1 and the Jolpica cross-check

- **FastF1** is the entry point: event schedule, and its Ergast/**Jolpica** client for the official
  classification and an independent copy of every lap time.
- **FastF1 live timing** (full F1 timing archive) is used when available. Since FastF1 3.10 that
  archive requires an **F1TV subscription** (it returns HTTP 401 otherwise). Set `F1_USERNAME` /
  `F1_PASSWORD` and the pipeline uses it automatically (`--source fastf1` to force it).
- Without a login, the pipeline uses **OpenF1**, which republishes the same F1 timing feed
  publicly: laps and sectors, stints and compounds, pit lane times, race control messages,
  positions and weather.
- Every race is **cross-checked against Jolpica**: in the 2026 Australian GP 98% of 1,003 laps match to
  the millisecond. Missing lap times are filled from Jolpica.

Data problems found and fixed (each is covered by a test):

- **OpenF1's stint list cannot be used as it is.** A stint can start on the in-lap; a pass through the pit lane
  without a tyre change (Monaco 2026, sent through under the safety car) opens a new one; some stops have none
  (Kuala Lumpur). `tyredeg/stints.py` rebuilds the tyre sets from the compound, the starting tyre age and whether the
  car stood still. Checked against all 688 stationary stops of 2026: every one starts a new set except six where the
  car rejoined on the same tyres after repairs or a penalty.
- **OpenF1 pit records can carry the wrong lap.** In Australia every stop is listed on lap 46. Records are matched to in-laps by timestamp.
- **Jolpica rate limits and pagination.** Pages hold at most 100 rows; requests back off on HTTP 429, and a race
  whose cross-check failed is not cached, so the next run retries it.
- **Red flags only in the message text** (Monza 2026: the flag field is empty). Detected from "RED FLAG - RACE
  SUSPENDED"; the suspension runs to the restart, ends any safety-car period, and a tyre change during it costs
  nothing. "CHEQUERED FLAG" and stewards' notes about a "red flag infringement" are not red flags.
- **The winner's cool-down lap** (Spa 2026: a "lap 45" in a 44-lap race) is dropped.
- **The whole field pitting under one safety car** (Las Vegas 2026) leaves no cars to measure green-flag pit loss
  against; it is then estimated from pit-lane time of normal stops, and the report says so.

## Formula 1 context built into the analysis

All season assumptions live in `tyredeg/regulations.py` with their source and confidence.

- **2026 cars**: 768 kg minimum (down from 800), narrower 18-inch Pirelli tyres (fronts -25 mm,
  rears -30 mm), five dry compounds C1-C5 (C6 dropped). Soft/medium/hard are relative labels:
  each weekend uses three of C1-C5.
- **Fuel**: limited by energy flow (3000 MJ/h, about 75 kg/h) rather than mass. The often-quoted
  ~70 kg race load is unofficial, so the fuel effect is *measured* from the data and only
  compared with physics (load ÷ laps × ~0.033 s/kg).
- **Following**: DRS is gone; Overtake Mode gives a car within 1 s extra electrical energy.
  So "following" is split into <1 s (Overtake Mode range) and 1-2 s (dirty air) and both are
  measured.
- **Power unit**: about half the power is electric; energy harvesting and deployment (clipping,
  super clipping) changes lap times without any tyre effect. That noise is reported, not
  hidden.
- **Sporting rules**: two dry compounds must be used (enforced in the strategy search); stops under
  VSC/SC are cheaper because the cars staying out are slow too.

## Method

**1. Clean laps, with a reason for every exclusion.** Opening laps 1-3, in/out-laps, SC/VSC/red
flag laps and the two laps after them, double yellows, wet running, deleted laps, laps with blue
flags, the first lap on a new set, mistakes (>5 s off pace) and robust in-stint outliers (3.5 MAD).
SC/VSC/flag periods are parsed from race-control messages and matched to each driver's own lap
times, not the leader's lap count.

**2. Traffic.** For each lap, the gap to the car physically ahead at the timing line (any lap, so
backmarkers count), averaged over the start and end of the lap.

**3. Race model: two-way fixed effects.**

```
lap_time = driver + lap + compound + compound × tyre_age + close_following + dirty_air + ε
```

- The **lap** term absorbs everything all cars share on that lap: fuel burn, rubbering-in,
  temperature, wind. It assumes no shape for them, so no fuel load needs to be known.
- The **driver** term absorbs car and driver pace.
- Wear and compound pace are then identified by comparing cars on different tyres or tyre
  ages on the same lap, and by each car's tyre-age reset at its stop.
- Standard errors are clustered by driver.

Two cross-checks:

- **Within-stint estimate:** wear measured on fuel-corrected times, compared with the race model.
- **Fuel sensitivity:** the within-stint estimate re-run at 0.5-1.5 × the physics fuel effect.

**4. Stint wear.** For every stint:

- a robust (Theil-Sen) slope with a 90% CI, on model-adjusted times;
- empirical-Bayes shrinkage of noisy stints toward the compound mean;
- a **cliff test**, reported only when two joined lines beat one line by BIC.

**5. Pit-stop cost.** In-lap + out-lap against the cars that did *not* stop on those two laps,
corrected for each car's pace. A stop under VSC/SC then shows its real discount, and a stop
made just as a VSC ended shows none.

**6. Why did the strategy cost time?**

- **Gap decomposition**: the real gap to a reference driver is split lap by lap into start, pit-stop
  laps, SC/VSC laps and racing laps. Racing laps are split by the model into base pace, tyre age,
  compound, traffic and an unexplained residual. The parts sum exactly to the real gap.
- **Counterfactual strategies**: every legal 1- and 2-stop plan is priced from three things:
  - the field's wear rates × this car's own wear factor (capped 0.7-1.5);
  - compound pace;
  - the real cost of stopping on each lap.

  It reports three answers:
  - pit-timing cost on tyres alone;
  - pit-timing cost with hindsight of the neutralisations;
  - the difference against the plan most of the field ran.

  The model optimum is shown with a 90% range from 400 draws of the estimates' uncertainty, and
  labelled as an upper bound.

## Findings (2026 season, all 23 races)

17,564 of 26,905 laps (65%) survive cleaning. São Paulo (36% of laps wet) is left out of wear
comparisons: on a drying track, wear and the track itself cannot be separated.

1. **Fuel burn hides tyre wear.** Fuel burn plus track evolution make the car faster by a median 0.051 s per lap
   (0.024-0.069 across circuits; physics alone predicts ~0.038). That is about as much as a typical tyre loses per
   lap, so raw lap times often stay flat or *fall* through a stint while the tyres are wearing. Reading wear off a
   raw lap-time-vs-age scatter gets the sign wrong.
2. **The circuit matters more than the compound.** Median wear in dry races is nearly the same for all three: soft
   +0.045, medium +0.044, hard +0.045 s per lap of age. Between circuits it differs tenfold: Barcelona (soft and medium
   +0.14, hard +0.11), Spa's softs (+0.15) and Shanghai's mediums (+0.12) at the top; Canada, Monaco's softs and Baku
   almost none. In an average race 43% of finishers stopped once.
3. **Track temperature does not explain wear across circuits.** No compound shows a detectable association
   (Spearman |ρ| ≤ 0.17, p ≥ 0.45, 17-22 races). Layout, surface and Pirelli's compound allocation dominate;
   temperature effects, if any, need within-race data to see.
4. **Following costs more than it used to buy.** Running within 1 s of another car costs a median +0.28 s/lap
   (1-2 s: +0.09). It is worst at Monaco (+1.60), Spain (+0.89) and Hungary (+0.87), and turns *negative* at Las Vegas,
   Monza and Montreal, where the tow and Overtake Mode on long straights outweigh the lost downforce.
5. **A green-flag pit stop costs a median 23.5 s** (19.7 s Zandvoort to 33.0 s Shanghai). A stop under a VSC saves about
   six seconds (Norris, Australia lap 11: -5.9 s; Antonelli, Monza lap 28: -6.2 s), but only if it is made before the VSC
   ends: Norris's second VSC stop came as it ended and was no cheaper than a green-flag stop, and the hindsight-best
   timing of his two stops was 16 s quicker than what he ran.
6. **The costliest calls are about the plan, not the pit lap.** For top-10 finishers, the best pit laps for the same
   compounds were worth a median 1.4 s (under 2 s for 54% of them). Running a different plan from the field's most
   common one was worth a median 3 s either way, and up to 50 s (Lawson's three-stop in Mexico City against the field's
   two-stop). These are model estimates that ignore track position, so they are upper bounds on what was available.

## Limitations (stated in every report)

- **Tyre management.** Drivers deliberately slow down to save tyres, so measured wear is partly a choice.
- **2026 energy management.** Harvesting, clipping and Overtake Mode change lap times with no tyre effect. They sit in the residual.
- **No tyre telemetry.** Tyre temperatures and pressures are not public, so graining and overheating are inferred from lap times only.
- **Not modelled:** which new tyre sets each team still had, track position after a stop, and the undercut/overcut fight.
  The counterfactual optimum is an upper bound, not a recommendation.
- **Short or traffic-heavy stints have wide intervals.** They are shown, never hidden.
- **Wet and mixed races.** On a drying track conditions change faster than tyres wear. Races with more than 20%
  wet laps carry a warning and are kept out of season wear comparisons; when fewer than two slick compounds
  have enough clean laps, no strategy counterfactual is priced.
