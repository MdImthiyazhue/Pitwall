# Pitwall

**Ask anything about a Formula 1 session and get the answer as charts, telemetry and a written
explanation, computed from the official timing data.**

Pitwall is a post-race analysis application for fans, content creators and anyone who wants the
kind of debrief a race-strategy engineer gives on Sunday night. Type a question in plain English:

> *Why did Russell lose to Antonelli at Monza?*
> *Compare Norris and Verstappen in Suzuka qualifying.*
> *How fast did the tyres degrade in Bahrain?* … *and in Singapore?*

It works out the season, Grand Prix, session and drivers you mean, runs the analysis on the real
data, and streams back an answer with charts, tables and follow-up questions. Any answer, or the
whole conversation, exports as a self-contained HTML report.

**How it answers.** Pitwall does the work; a language model (Gemini) only plans and phrases it:

1. **Plan:** the model reads the question and picks Pitwall's analyses and searches (all at once, in parallel).
2. **Compute:** Pitwall runs them on the timing data, tyre models, FIA rulebook, stewards' decisions and its
   facts store (Wikipedia infoboxes: current team principals, owners, drivers).
3. **Write:** the model writes a clear, conversational answer from Pitwall's results only.
4. **Verify:** Pitwall checks every number in that answer against its own results. Sentences with a number it
   did not produce are removed; if too much fails, Pitwall's own write-up is shown instead.

Charts follow the request. Telemetry can be limited to chosen channels (speed, throttle, brake, gear, RPM, gap),
laps and drivers, with turns highlighted on the traces and the track map (corner positions from the official
circuit layout; chicanes are treated as one complex) and a close-up. Ask for "the lap where X got the penalty" and
Pitwall finds the lap, turn and other car from the stewards' decision and race control, then shows both cars on
that lap with a corner-by-corner readout. Per-lap charts (lap times, sectors, gaps, positions) take any lap range.

People and announcements outside the saved articles are looked up on Wikipedia while you wait (cached for a
day; the article joins the knowledge base at the next refresh), and every headline the news feeds carry is kept
in a searchable archive, so recent signings and staff changes (a new race engineer, a team boss resigning) are
answered and attributed to the outlet that reported them.

Season leaderboards rank every driver across all races: places gained on lap 1 and from grid to flag, the
biggest single-race climbs, pit stop and pit lane times, overtakes, and wins, podiums and non-finishes. For a
time penalty, Pitwall works out where the driver would have been classified without it. Telemetry comparisons
split the lap corner by corner. Asked for a format (a thread, a Shorts script, a carousel, a debrief), the writer
uses it, still with only Pitwall's numbers.

The chart that supports the answer appears under it; everything else Pitwall computed is one click away, with
sources collapsed at the bottom. Without a Gemini key the built-in engine answers on its own, unlimited.

**Home page.** Date-wise F1 headlines from BBC Sport, Autosport, Motorsport.com, Formula1.com, RaceFans and
PlanetF1, with the same story merged across outlets and a breaking-news banner when three or more outlets
report a story within eight hours. Stories open on the publisher's site; one click asks Pitwall about them.

**Beyond the timing screen.** Pitwall's knowledge base holds:

- the **FIA rulebook**: all six sections of the 2026 F1 Regulations (general, sporting, technical, two financial,
  operational), the 2027 sporting regulations and the International Sporting Code, split into ~2,000 citable clauses;
- the **stewards' decisions** of 2021-2026: every infringement, decision and right-of-review document, parsed into
  structured incidents (driver, session, fact, rule cited, penalty, reasoning) so precedents can be compared;
- **people, teams and business**: Wikipedia articles on drivers, team principals, officials, team ownership,
  Liberty Media and FOM, the Concorde Agreement, the cost cap, famous controversies, and every season and race report.

## What it can answer

| Area | Examples | What you get |
|---|---|---|
| Race story | *Who won the last race? What happened in Baku?* | Podium, classification with grid and places gained, KPIs, lap-by-lap position chart |
| Team battles | *How did McLaren finish ahead of Ferrari in the last race? How did Ferrari do at Monza?* | Who came out ahead and why, reasons ranked by time (strategy, qualifying, start, pace, pit crew, retirements, penalties), exact split of the gap between the lead cars; corrects a wrong premise |
| One driver's race | *How did Verstappen do at the Red Bull Ring? Hamilton in Monaco* | Grid to finish, strategy, pace rank among finishers, teammate, where time went to the car ahead |
| Gaps and battles | *Gap between Leclerc and Hamilton in Monaco* | Gap-to-leader chart with SC/VSC/red-flag shading, head-to-head gap by lap |
| Race pace | *Who had the best race pace in Austin?* | Clean-lap distributions (pit laps, safety cars and lap 1 removed), pace ranking, consistency |
| Tyre strategy | *Show the strategies in Singapore* | Stint timeline, most common plans, quickest pit stops |
| Tyre degradation | *How fast did the tyres degrade in Bahrain?* | Wear per compound with 90% intervals, corrected for fuel, track evolution, traffic and SC |
| Strategy cost | *Why did Russell lose to Antonelli at Monza?* | Exact split of the gap (start, pit stops, neutralisations, pace, tyres, traffic), better pit windows, the field's plan |
| Pit stops | *How much did a pit stop cost in Mexico?* | Time lost per stop measured against cars that stayed out, VSC/SC discounts |
| Telemetry | *Hamilton vs Leclerc braking in Monaco qualifying*, *Max vs Lando lap 20 at Zandvoort* | Speed, throttle, brake, gear and RPM traces, time delta, track map of who was faster where |
| Qualifying | *Who was on pole in Brazil?* | Q1/Q2/Q3 times, gap to pole, eliminations |
| Practice | *Long-run pace in FP2 at Suzuka* | One-lap ranking and long-run (race simulation) pace and wear |
| Fastest laps and speed | *Fastest lap and top speeds at Monza* | Best laps, best sectors, ideal lap, speed traps |
| Race control and weather | *Penalties and safety cars in Baku*, *Did it rain in Spa?* | Flags, penalties, deleted laps, track and air temperature, rain |
| Overtakes | *Who made the most overtakes in Shanghai?* | Overtakes made and suffered, places gained from the grid |
| Stewards and incidents | *Why was Norris penalised in Abu Dhabi? Was it fair?* | What happened (race control, data), the rule (article and page), the stewards' reasoning and precedent from similar cases; debated calls presented from both sides |
| Regulations | *What does the rulebook say about leaving the track? How many power units can a driver use?* | The governing clauses with article numbers, edition and a link to the PDF page |
| People and business | *Who owns Formula One? How does the cost cap work? Who is Ayao Komatsu?* | Answers from the knowledge base with sources |
| Season | *Championship standings*, *Leclerc vs Hamilton head to head*, *How has Piastri done this season?* | Points progression, teammate head-to-heads, a driver's season, tyre wear by circuit |
| Reports | *Give me a full report on the Las Vegas Grand Prix* | A multi-section debrief, exportable as HTML |

Follow-ups keep the context: after *Why did Russell lose to Antonelli at Monza?*, ask *what about
Hamilton?*, *and in Singapore?* or *show his telemetry*.

The **Race hub** has the same analyses as a dashboard for any session (FP1 to the race), with
driver and lap pickers. The **Season** page has the championship, teammate head-to-heads, each
driver's season and tyre wear by circuit.

## How it works

```
 question ──▶ engine/nlu.py ──────▶ engine/answer.py ──▶ analysis/*  ──▶ blocks (text, KPIs, charts, tables)
              intent + season,       picks the session,     race, quali,      streamed to the UI (SSE),
              GP, session, drivers,  runs the analysis,     telemetry,        rendered in the app or
              laps, follow-up        suggests follow-ups    tyres, season     written into an HTML report
              context                                           │
                                                                ▼
                                       data/  OpenF1 timing + telemetry, cached on disk (catalog, session,
                                              telemetry) · tyredeg/  fuel-, traffic- and SC-corrected tyre models
```

- **Understanding questions without a language model.** The entry list and calendar come from the
  season's own data, so names, nicknames (*Max*, *Checo*), team names and circuit names (*Monza*,
  *Interlagos*, *COTA*) resolve to real drivers and Grands Prix. Twenty-two intents are scored from
  the question; ambiguous cases follow rules (two drivers + "vs" in qualifying → telemetry).
- **Telemetry done carefully.** OpenF1 samples cars at about 4 Hz with gaps of up to a second, so
  distance comes from the car's X/Y track rather than integrating speed across gaps. The time delta
  is pinned to the official lap times. Teammates share a colour, so the second driver is always
  dashed.
- **Fresh after every race.** A session's data appears about an hour after it ends, but results can still
  change for days (post-race penalties, reviews). Until a race has *settled* (96 hours after the flag) every cache
  holding it (timing data, loaded sessions, tyre models, season tables, Race hub views) is re-checked every 20
  minutes; after that Pitwall fetches it one final time and keeps it. An empty answer from the data feed is never
  kept as final for a race that has not settled. After each Grand Prix the server also refreshes the stewards'
  decisions and Wikipedia in the background (3 hours after the race, the next day, and when it settles) and
  rebuilds the knowledge base; `python -m pitwall.knowledge.refresh --force` does the same by hand.
- **Tyre analysis.** Strategy questions use the `tyredeg` engine described below. It removes fuel
  burn, track evolution, traffic and safety cars before calling anything tyre wear.

## Run it

```bash
python -m venv .venv && .venv\Scripts\activate           # Windows (source .venv/bin/activate elsewhere)
pip install -e ".[dev]"
cd web && npm install && npm run build && cd ..             # the web app (Node 20+)
uvicorn pitwall.api:app --port 8000                         # open http://localhost:8000
```

- **Knowledge base** (rulebook, stewards' decisions, articles), built once:
  ```bash
  python -m pitwall.knowledge.stewards_crawl --with-regulations 2026 2025 2024 2023 2022 2021   # FIA asks for 10 s between requests: hours
  python -m pitwall.knowledge.ingest                                                             # parse, chunk, index (minutes)
  ```
- **AI agent:** put `GEMINI_API_KEY=...` in a `.env` file in the project folder (free key at aistudio.google.com).
- `python -m pitwall.warm 2026` downloads every finished 2026 session once (about 30 minutes; OpenF1
  allows about 30 requests a minute). After that every answer is instant. Without it, a session
  downloads the first time someone asks about it (10-30 s).
- For front-end development, run `npm run dev` in `web/` (port 5173, proxies `/api` to :8000).
- `pytest -q` runs 56 offline tests: synthetic races with known answers, stubbed calendars, the knowledge pipeline, the agent loop (simulated model), the
  telemetry maths and the API.
- API docs: `http://localhost:8000/api/docs`.

**Deploying:** see [deploy/DEPLOY.md](deploy/DEPLOY.md). One Docker image; the free, always-on
option is an Oracle Cloud Always Free VM with the included Docker Compose + Caddy (HTTPS) setup;
Render is the five-minute alternative that sleeps when idle.

**Optional AI and access control:** set `GEMINI_API_KEY` to enable the fallback. Built-in answers
are unlimited; AI answers are limited per visitor and per day unless the visitor enters one of
the `PITWALL_ACCESS_KEYS` (sidebar → *Access*).

## The tyre-strategy engine (`tyredeg`)

Pitwall grew out of a study of one question: *why did a tyre strategy cost a driver time?* Slower
laps do not prove tyre degradation: fuel burn, track evolution, traffic, safety cars and weather
all change lap times too. `tyredeg` separates them. Its method and its findings across all 23 races
of 2026 are below. `python -m tyredeg season 2026` reruns the study and feeds the Season page's
tyre view.

### Data: FastF1, OpenF1 and the Jolpica cross-check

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

- **OpenF1 stints start one lap early.** They begin on the in-lap, so Norris's lap-11 stop appeared as "Hard → Hard".
  Stints are rebuilt from pit-out laps; OpenF1 only supplies compound and set age.
- **OpenF1 pit records can carry the wrong lap.** In Australia every stop is listed on lap 46. Records are matched to in-laps by timestamp.
- **Jolpica rate limits and pagination.** Pages hold at most 100 rows; requests back off on HTTP 429, and a race
  whose cross-check failed is not cached, so the next run retries it.
- **Red flags only in the message text** (Monza 2026: the flag field is empty). Detected from "RED FLAG - RACE
  SUSPENDED"; the suspension runs to the restart, ends any safety-car period, and a tyre change during it costs
  nothing. "CHEQUERED FLAG" and stewards' notes about a "red flag infringement" are not red flags.
- **Pit-lane drive-throughs counted as stops** (Monaco 2026: cars sent through the pit lane under the safety car).
  A pit visit only starts a new stint if the tyre set changes (compound, or set age that does not continue).
- **The winner's cool-down lap** (Spa 2026: a "lap 45" in a 44-lap race) is dropped.
- **The whole field pitting under one safety car** (Las Vegas 2026) leaves no cars to measure green-flag pit loss
  against; it is then estimated from pit-lane time of normal stops, and the report says so.

### Formula 1 context built into the analysis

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

### Method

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

### Findings (2026 season, all 23 races)

17,568 of 26,905 laps (65%) survive cleaning. São Paulo (36% of laps wet) is left out of wear
comparisons: on a drying track the soft "improved" by 0.17 s per lap of age, which is the track, not the tyre.

1. **Fuel burn hides tyre wear.** Fuel burn plus track evolution make the car faster by a median
   0.047 s per lap (0.029-0.066 across circuits; physics alone predicts ~0.038). That is **larger
   than typical tyre wear**: raw lap times usually *fall* through a stint even while the tyres
   are wearing. Reading wear off a raw lap-time-vs-age scatter gets the sign wrong.
2. **2026 tyres wear slowly, and track matters more than compound.** Median wear in dry races: soft
   +0.035, medium +0.036, hard +0.026 s per lap of age. Barcelona was the outlier (soft +0.14,
   medium +0.13); Monaco, Canada, Baku and Austria showed almost none. This is consistent with 57%
   of finishers one-stopping in an average race.
3. **Track temperature does not explain wear across circuits.** No compound shows a detectable
   association (Spearman |ρ| ≤ 0.24, p ≥ 0.28, 17-22 races). Layout, surface and Pirelli's compound
   allocation dominate; temperature effects, if any, need within-race data to see.
4. **Following costs more than it used to buy.** Running within 1 s of another car costs a median
   +0.30 s/lap (1-2 s: +0.09). It is worst at Monaco (+1.48), Spain (+0.89) and Hungary (+0.80), and
   turns *negative* at Las Vegas, Montreal and Monza, where the tow and Overtake Mode on long
   straights outweigh the lost downforce.
5. **A green-flag pit stop costs a median 23.5 s** (19.8 s Miami/Zandvoort to 33.0 s Shanghai).
   A stop under a VSC saves several seconds (Norris, Australia lap 11: -4.9 s; Antonelli, Monza:
   -13.9 s), but only if it is made before the VSC ends: Norris's second VSC stop came as it ended
   and was no cheaper than a green-flag stop, and the hindsight-best timing of his two stops was
   16 s quicker than what he ran.
6. **The costliest calls are about the plan, not the pit lap.** For top-10 finishers, the best pit
   laps for the same compounds were worth a median 1.8 s (under 2 s for half of them). Running a
   different plan from the field's most common one was worth a median 5 s either way, and up to
   42 s (Verstappen's three-stop in Barcelona against the field's medium-hard one-stop). These are
   model estimates that ignore track position, so they are upper bounds on what was available.

### Limitations (stated in every report)

- **Tyre management.** Drivers deliberately slow down to save tyres, so measured wear is partly a choice.
- **2026 energy management.** Harvesting, clipping and Overtake Mode change lap times with no tyre effect. They sit in the residual.
- **No tyre telemetry.** Tyre temperatures and pressures are not public, so graining and overheating are inferred from lap times only.
- **Not modelled:** which new tyre sets each team still had, track position after a stop, and the undercut/overcut fight.
  The counterfactual optimum is an upper bound, not a recommendation.
- **Short or traffic-heavy stints have wide intervals.** They are shown, never hidden.
- **Wet and mixed races.** On a drying track conditions change faster than tyres wear. Races with more than 20%
  wet laps carry a warning and are kept out of season wear comparisons; when fewer than two slick compounds
  have enough clean laps, no strategy counterfactual is priced.

## Project layout

```
pitwall/             the application
  api.py             FastAPI: REST views, streaming chat (SSE), reports, rate limits, serves the web app
  agent/             agent.py (Gemini plans tool calls and writes cited answers), tools.py (the analyses and searches it may call), llm.py
  knowledge/         rulebook + stewards' decisions + Wikipedia: crawl, parse (regulations.py, stewards.py), BM25 index
  engine/            built-in engine without a model: nlu.py (question → intent + entities), answer.py, knowledge.py
  analysis/          race.py, quali.py, telemetry.py, tyres.py, season.py: each returns answer blocks
  data/              store.py (OpenF1 client, cache, rate limit), catalog.py, session.py, telemetry.py
  blocks.py charts.py report.py warm.py
web/                 React + TypeScript + Tailwind front end (Vite), Plotly charts
tyredeg/             tyre-degradation and strategy-cost engine (models, cleaning, counterfactuals)
deploy/              Docker Compose + Caddy, environment template, deployment guide
Dockerfile render.yaml
tests/               offline tests for both packages
legacy/              earlier prototypes (strategy engine, Streamlit app)
```

## Credits and disclaimer

UI ideas were inspired by Tom Shaw's open-source F1 projects: the insight windows of
[f1-race-replay](https://github.com/IAmTomShaw/f1-race-replay), the chat layout and suggested questions
of [formula-chat](https://github.com/IAmTomShaw/formula-chat), the race banner and podium cards of
[f1-race-report](https://github.com/IAmTomShaw/f1-race-report) and the lap-trace panels of
[racing-lap-trace-python](https://github.com/IAmTomShaw/racing-lap-trace-python). No code was copied.

Data: [OpenF1](https://openf1.org), [FastF1](https://docs.fastf1.dev/) and Jolpica (Ergast). Regulations and stewards' decisions: published by the FIA (fia.com), fetched at the 10-second crawl delay its robots.txt requests. Articles: Wikipedia, CC BY-SA 4.0. Pitwall is
unofficial and not associated with Formula 1. F1, FORMULA 1 and related marks belong to Formula One
Licensing B.V.
