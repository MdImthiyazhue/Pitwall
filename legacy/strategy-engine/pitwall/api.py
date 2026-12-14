from functools import wraps
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from . import priors as P, rival_model, scenarios, service, synthetic, telemetry
from .data import load_race

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="Pit Wall")
PRI = P.load(ROOT / "data" / "priors.json")
RIVAL = rival_model.load(ROOT / "data" / "rival_pit.joblib")
try:
    import sqlite3
    from .driver_index import shrunk_wear
    PRI = {**PRI, "driver_wear": shrunk_wear(__import__("pandas").read_sql("SELECT * FROM driver_index", sqlite3.connect(ROOT / "data" / "pitwall.db")))}
except Exception:
    pass


def _df(year, gp, demo):
    return synthetic.make_race(seed=11) if demo else load_race(year, gp)


def guard(fn):
    @wraps(fn)
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:
            raise HTTPException(400, f"{type(e).__name__}: {e}")
    return w


@app.get("/api/scenarios")
@guard
def scen(year: int, gp: str, driver: str, lap: int, objective: str = "position", demo: bool = False):
    ctx = service.context(_df(year, gp, demo), PRI, driver.upper(), lap)
    ctx["rival_model"] = RIVAL
    return scenarios.scenario_table(ctx, PRI, objective)


@app.get("/api/board")
@guard
def board(year: int, gp: str, driver: str, lap: int, demo: bool = False):
    df = _df(year, gp, demo); now = df[df["LapNumber"] == lap].dropna(subset=["Position"]).sort_values("Position")
    lead = now["time_s"].iloc[0]
    rows = [{"position": int(r.Position), "driver": r.Driver, "gap_s": float(r.time_s - lead), "compound": r.Compound,
             "age": float(r.TyreLife), "stops": int(df[(df.Driver == r.Driver) & (df.LapNumber <= lap)]["Stint"].nunique() - 1)} for r in now.itertuples()]
    h = df[(df["Driver"] == driver.upper()) & (df["LapNumber"] <= lap)]
    stints = [{"stint": int(k), "compound": g["Compound"].iloc[0], "start": int(g["LapNumber"].min()), "end": int(g["LapNumber"].max())} for k, g in h.groupby("Stint")]
    return {"rows": rows, "stints": stints, "lap": lap, "total_laps": int(df["total_laps"].iloc[0])}


@app.get("/api/map")
@guard
def track(year: int, gp: str, lap: int, demo: bool = False):
    df = _df(year, gp, demo); pos = {r.Driver: r.Position for r in df[df["LapNumber"] == lap].itertuples()}
    if demo:
        return {"track": synthetic.demo_track().tolist(), "cars": synthetic.demo_cars(df, lap)}
    s = telemetry.load_full(year, gp)
    return {"track": telemetry.track_outline(s), "cars": telemetry.car_positions(s, lap, pos)}


@app.get("/api/telemetry")
@guard
def tel(year: int, gp: str, driver: str, lap: int, demo: bool = False):
    return synthetic.demo_telemetry() if demo else telemetry.lap_telemetry(telemetry.load_full(year, gp), driver.upper(), lap)


@app.get("/api/weather")
@guard
def weather(year: int, gp: str, driver: str, lap: int, demo: bool = False):
    if demo:
        return synthetic.demo_weather()
    df = load_race(year, gp); t = df[(df.Driver == driver.upper()) & (df.LapNumber == lap)]["time_s"].iloc[0]
    return telemetry.weather_at(telemetry.load_full(year, gp), float(t))


@app.get("/api/compare")
@guard
def compare(year: int, gp: str, driver: str, lap: int, demo: bool = False):
    if demo:
        return synthetic.demo_compare()
    df = _df(year, gp, demo); ctx = service.context(df, PRI, driver.upper(), lap)
    return telemetry.compare(telemetry.load_full(year, gp), driver.upper(), ctx["rv_drv"], lap)


@app.get("/api/feed")
@guard
def feed(year: int, gp: str, lap: int, demo: bool = False):
    return synthetic.demo_feed(lap) if demo else telemetry.race_feed(telemetry.load_full(year, gp), lap)


@app.get("/api/gaps")
@guard
def gaps(year: int, gp: str, driver: str, lap: int, demo: bool = False):
    df = _df(year, gp, demo); ctx = service.context(df, PRI, driver.upper(), lap); me, rv = driver.upper(), ctx["rv_drv"]
    a = df[(df.Driver == me) & (df.LapNumber <= lap)].set_index("LapNumber")["time_s"]; b = df[(df.Driver == rv) & (df.LapNumber <= lap)].set_index("LapNumber")["time_s"]
    g = (a - b).dropna()
    return {"rival": rv, "laps": [int(i) for i in g.index], "gap_s": [float(x) for x in g.values]}


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="ui")
