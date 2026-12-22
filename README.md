# Pitwall

**Ask anything about a Formula 1 session and get a clear written answer with charts and telemetry, computed from
the official timing data.**

[![tests](https://github.com/MdImthiyazhue/Pitwall/actions/workflows/tests.yml/badge.svg)](https://github.com/MdImthiyazhue/Pitwall/actions/workflows/tests.yml)

**Project overview:** [slides as PDF](docs/Pitwall.pdf) · [PowerPoint](docs/Pitwall.pptx)

![Pitwall answering why Norris was penalised in Abu Dhabi and whether it was fair](docs/images/answer.png)

Pitwall is a post-race analysis app for fans, content creators and anyone who wants the debrief a strategy engineer
gives on Sunday night:

> *Why did Russell lose to Antonelli at Monza?* · *Why was Norris penalised in Abu Dhabi, and was it fair?*
> *Show the telemetry of that lap with the turn highlighted* · *Who will be Max's race engineer in 2027?*
> *Make a tweet thread comparing Russell and Norris in Abu Dhabi*

| Page | What it does |
|---|---|
| **Home** | F1 headlines by day from six outlets, the same story merged across them, a breaking-news banner, the latest podium |
| **Ask Pitwall** | Questions in plain English, answered in prose with the chart that supports it; everything else is one click away |
| **Race hub** | Every analysis as a dashboard for any session since 2023, with driver and lap pickers |
| **Season** | Championship, teammate head-to-heads, each driver's season, tyre wear by circuit |

Any answer, view or whole conversation exports as a self-contained HTML report.

## How it answers

Pitwall does the work; a language model (Gemini) only understands the question and phrases the result.

1. **Plan:** the model reads the question and picks Pitwall's analyses and searches.
2. **Compute:** Pitwall runs them, in parallel, on timing data, tyre models, the FIA rulebook, stewards' decisions,
   articles and news.
3. **Write:** the model writes the answer from Pitwall's results only.
4. **Verify:** Pitwall checks every number in the text against its own results. A sentence with a number it did not
   produce is removed; if too much fails, Pitwall's own write-up is shown instead.

An F1 question is always looked up, even if the model plans nothing. Without a Gemini key, over the usage limit, or
when the model is down, the built-in engine (`pitwall/engine`) answers on its own, unlimited.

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
| Season rankings | *Who gained the most places on lap 1? Slowest pit crew?* | Lap-1 and race gains, biggest single-race climbs, pit stops, overtakes, wins, podiums and non-finishes |
| Custom charts | *Only speed and brake, turns 1 and 2, zoomed in*, *Gap between Norris and Russell from lap 45* | Exactly the traces, laps, drivers and turns asked for |
| Incidents | *Show the lap where Norris got his penalty*, *Where would he have finished without it?* | The incident lap, turn and other car found from the documents; the result without the penalty |
| Creator formats | *A 30-second script*, *5 stats for a carousel* | The requested format, still with only Pitwall's numbers |

Follow-ups keep the context: after *Why did Russell lose to Antonelli at Monza?*, ask *and in Singapore?* or
*show his telemetry*.

## Data

| Source | Used for |
|---|---|
| [OpenF1](https://openf1.org) | Laps, sectors, telemetry (~4 Hz), positions, stints, pit stops, race control, weather, results (2023 onwards) |
| [Jolpica](https://github.com/jolpica/jolpica-f1) | The official starting grid; a cross-check of lap times for the tyre model |
| MultiViewer | Corner numbers and positions for each circuit |
| [FIA](https://www.fia.com) | 2026 F1 Regulations, 2027 sporting rules, International Sporting Code, stewards' decisions 2021-2026 |
| Wikipedia | People, teams, business, seasons; looked up live when a question needs an article that is not saved |
| BBC Sport, Autosport, Motorsport.com, Formula1.com, RaceFans, PlanetF1 | Headline, summary and link only |

**Fresh after every race.** Data appears about an hour after a session. Results can still change for days, so until a
race has *settled* (96 hours) everything built on it is re-checked every 20 minutes, then fetched once more and kept.
After each Grand Prix the server refreshes the stewards' decisions and Wikipedia by itself.

**Known limits.** Telemetry is sampled about four times a second, so braking points are good to roughly ±15 m. Overtake
counts come from timing loops and include some moves on lapped cars and around pit stops. The tyre model's limits are
listed in [docs/tyre-study.md](docs/tyre-study.md).

## Run it

Python 3.10+ and Node 20+.

```bash
python -m venv .venv && .venv\Scripts\activate            # Windows (source .venv/bin/activate elsewhere)
pip install -e ".[dev]"
cd web && npm install && npm run build && cd ..
uvicorn pitwall.api:app --port 8000                       # http://localhost:8000, API docs at /api/docs
```

Optional, each needed once:

```bash
python -m pitwall.warm 2026                               # download the season and build its tyre models (~30 min)
python -m pitwall.knowledge.stewards_crawl --with-regulations 2026 2025 2024 2023 2022 2021
python -m pitwall.knowledge.ingest                        # index rulebook, decisions and articles (minutes)
```

The stewards' download takes hours because the FIA asks for 10 seconds between requests; it resumes where it stopped.
Without `warm`, a session downloads the first time someone asks about it.

**AI answers:** put `GEMINI_API_KEY=...` in a `.env` file in the project folder (free key at aistudio.google.com). They
are limited per visitor and per day; people holding one of the `PITWALL_ACCESS_KEYS` (Home page → *Team access*) are not.
All settings are listed in [deploy/DEPLOY.md](deploy/DEPLOY.md#configuration).

**Development:** `npm run dev` in `web/` (port 5173, proxies `/api` to :8000). `pytest -q` runs the tests; they never
touch the network.

**Deploying:** one Docker image; see [deploy/DEPLOY.md](deploy/DEPLOY.md).

## Project layout

```
pitwall/               the application
  api.py               FastAPI: views, streaming chat (SSE), reports, limits, serves the web app
  agent/               the AI path: agent.py (plan, compute, write, verify), llm.py (Gemini), and the tools it may call:
                       tools.py (sessions, season, registry), rulings.py (rules, stewards), passages.py (articles, news)
  engine/              answers without a model: nlu.py (question to intent and entities), answer.py, knowledge.py
  analysis/            race, quali, telemetry, tyres, season, compare: each returns answer blocks
  data/                OpenF1 client and cache, calendar, sessions, telemetry, circuits, official grid, freshness
  knowledge/           crawl, parse and index the rulebook, decisions and articles; post-race refresh; live lookup
  news.py present.py report.py blocks.py charts.py warm.py
tyredeg/               tyre-degradation and strategy engine (docs/tyre-study.md)
web/                   React, TypeScript, Tailwind, Plotly (Vite)
tests/                 offline tests for all of it
deploy/                Docker Compose, Caddy, server seeding, deployment guide
docs/                  the overview slides and the tyre study (data, method, findings)
reports/               season study results the Season page reads
legacy/                an earlier strategy prototype and the first Streamlit app; not used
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
