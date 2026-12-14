"""One session's timing data as tidy DataFrames, loaded lazily and kept in a small memory cache."""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from functools import cached_property

import numpy as np
import pandas as pd

from . import catalog, freshness, store
from .catalog import SessionRef

COMPOUND_COLOURS = {"SOFT": "#E8002D", "MEDIUM": "#FFD12E", "HARD": "#E6E6E6", "INTERMEDIATE": "#43B02A",
                    "WET": "#0067AD", "UNKNOWN": "#8a8a99"}


def _naive(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, format="ISO8601").dt.tz_localize(None)


def readable_colour(hex_colour: str) -> str:
    """Team colours as published can be too dark on a dark background; lift them if needed."""
    h = str(hex_colour or "888888").lstrip("#")
    if len(h) != 6:
        return "#8a8a99"
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lum < 70:
        k = 70 / max(lum, 1)
        r, g, b = (min(255, int(c * k + 40)) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _merge_drive_throughs(st: pd.DataFrame) -> pd.DataFrame:
    """Join 'stints' that are the same tyre set.

    Under a safety car or red flag cars are sometimes sent through the pit lane without stopping
    (Monaco 2026). OpenF1 then opens a new stint whose starting age just continues the old one.
    """
    rows = []
    for _, g in st.groupby("driver_number", sort=False):
        cur, prev = None, None
        for r in g.to_dict("records"):
            # Compare with the previous *published* stint, not the merged one: a fresh set of the
            # same compound (age 0) must still start a new stint.
            if cur is not None and prev is not None and r["compound"] == prev["compound"]:
                age_end = prev["age_start"] + (prev["lap_end"] - prev["lap_start"] + 1)
                if prev["age_start"] <= r["age_start"] <= age_end + 1:
                    cur["lap_end"] = max(cur["lap_end"], r["lap_end"])
                    prev = r
                    continue
            if cur is not None:
                rows.append(cur)
            cur, prev = dict(r), r
        if cur is not None:
            rows.append(cur)
    out = pd.DataFrame(rows, columns=st.columns)
    out["stint"] = out.groupby("driver_number").cumcount() + 1
    return out


class Session:
    """Everything OpenF1 has for one session. Properties load on first use."""

    def __init__(self, ref: SessionRef):
        self.ref = ref
        self.loaded_at = time.time()
        self._ttl, self._final_after = freshness.policy(ref)

    def _get(self, endpoint: str, **params) -> pd.DataFrame:
        return pd.DataFrame(store.get(endpoint, ttl_s=self._ttl, final_after=self._final_after,
                                      session_key=self.ref.key, **params))

    # ------------------------------------------------------------------ who
    @cached_property
    def drivers(self) -> pd.DataFrame:
        d = self._get("drivers").drop_duplicates("driver_number")
        if d.empty:
            return pd.DataFrame(columns=["driver_number", "code", "name", "first_name", "last_name", "team", "colour"])
        out = pd.DataFrame({
            "driver_number": d["driver_number"].astype(int), "code": d["name_acronym"],
            "name": d["full_name"].str.title() if "full_name" in d else d["name_acronym"],
            "first_name": d.get("first_name", ""), "last_name": d.get("last_name", ""),
            "team": d["team_name"].fillna("Unknown"),
            "colour": d["team_colour"].map(lambda c: readable_colour(c) if isinstance(c, str) else "#8a8a99"),
            "headshot": d.get("headshot_url"),
        })
        # Teammates share a colour: mark the second driver so charts can dash them.
        out["second"] = out.groupby("team").cumcount() > 0
        return out.reset_index(drop=True)

    def driver(self, ident) -> pd.Series:
        d = self.drivers
        if isinstance(ident, (int, np.integer)) or str(ident).isdigit():
            hit = d[d["driver_number"] == int(ident)]
        else:
            hit = d[d["code"] == str(ident).upper()]
        if hit.empty:
            raise LookupError(f"{ident} did not take part in {self.ref.label}")
        return hit.iloc[0]

    def code(self, number: int) -> str:
        hit = self.drivers.loc[self.drivers["driver_number"] == int(number), "code"]
        return str(hit.iat[0]) if len(hit) else str(number)

    @property
    def colours(self) -> dict[str, str]:
        return dict(zip(self.drivers["code"], self.drivers["colour"]))

    # ------------------------------------------------------------------ laps
    @cached_property
    def laps(self) -> pd.DataFrame:
        raw = self._get("laps")
        if raw.empty:
            return pd.DataFrame()
        L = pd.DataFrame({
            "driver_number": raw["driver_number"].astype(int), "lap": raw["lap_number"].astype(int),
            "lap_time_s": pd.to_numeric(raw["lap_duration"], errors="coerce"),
            "s1": pd.to_numeric(raw.get("duration_sector_1"), errors="coerce"),
            "s2": pd.to_numeric(raw.get("duration_sector_2"), errors="coerce"),
            "s3": pd.to_numeric(raw.get("duration_sector_3"), errors="coerce"),
            "i1_speed": pd.to_numeric(raw.get("i1_speed"), errors="coerce"),
            "i2_speed": pd.to_numeric(raw.get("i2_speed"), errors="coerce"),
            "st_speed": pd.to_numeric(raw.get("st_speed"), errors="coerce"),
            "pit_out": raw.get("is_pit_out_lap", False).fillna(False).astype(bool),
            "lap_start": _naive(raw["date_start"]) if "date_start" in raw else pd.NaT,
        })
        L["lap_end"] = L["lap_start"] + pd.to_timedelta(L["lap_time_s"], unit="s")
        L = L.merge(self.drivers[["driver_number", "code", "team", "colour"]], on="driver_number", how="left")
        L = L.sort_values(["driver_number", "lap"]).reset_index(drop=True)
        L["pit_in"] = L.groupby("driver_number")["pit_out"].shift(-1).fillna(False).astype(bool)
        L = self._attach_tyres(L)
        return L

    def _attach_tyres(self, L: pd.DataFrame) -> pd.DataFrame:
        st = self.stints
        L["compound"], L["tyre_age"] = "UNKNOWN", np.nan
        for r in st.itertuples():
            m = (L["driver_number"] == r.driver_number) & L["lap"].between(r.lap_start, r.lap_end)
            L.loc[m, "compound"] = r.compound
            L.loc[m, "tyre_age"] = r.age_start + (L.loc[m, "lap"] - r.lap_start) + 1
        return L

    @cached_property
    def stints(self) -> pd.DataFrame:
        s = self._get("stints")
        if s.empty:
            return pd.DataFrame(columns=["driver_number", "code", "stint", "compound", "lap_start", "lap_end", "age_start"])
        s = s.dropna(subset=["lap_start", "lap_end"])
        out = pd.DataFrame({"driver_number": s["driver_number"].astype(int), "stint": s["stint_number"].astype(int),
                            "compound": s["compound"].fillna("UNKNOWN").str.upper(),
                            "lap_start": s["lap_start"].astype(int), "lap_end": s["lap_end"].astype(int),
                            "age_start": s["tyre_age_at_start"].fillna(0).astype(int)})
        out = _merge_drive_throughs(out.sort_values(["driver_number", "lap_start"]))
        out["code"] = out["driver_number"].map(self.code)
        return out.sort_values(["driver_number", "stint"]).reset_index(drop=True)

    @cached_property
    def pits(self) -> pd.DataFrame:
        p = self._get("pit")
        if p.empty:
            return pd.DataFrame(columns=["driver_number", "code", "lap", "lane_s", "stop_s", "date"])
        out = pd.DataFrame({"driver_number": p["driver_number"].astype(int), "lap": p["lap_number"],
                            "lane_s": pd.to_numeric(p.get("lane_duration", p.get("pit_duration")), errors="coerce"),
                            "stop_s": pd.to_numeric(p.get("stop_duration"), errors="coerce"),
                            "date": _naive(p["date"])})
        out["code"] = out["driver_number"].map(self.code)
        return out.sort_values("date").reset_index(drop=True)

    # ------------------------------------------------------------------ context
    @cached_property
    def race_control(self) -> pd.DataFrame:
        rc = self._get("race_control")
        if rc.empty:
            return pd.DataFrame(columns=["date", "lap", "category", "flag", "message", "driver_number"])
        rc["date"] = _naive(rc["date"])
        keep = [c for c in ["date", "lap_number", "category", "flag", "scope", "sector", "message", "driver_number"] if c in rc]
        return rc[keep].rename(columns={"lap_number": "lap"}).sort_values("date").reset_index(drop=True)

    @cached_property
    def weather(self) -> pd.DataFrame:
        w = self._get("weather")
        if w.empty:
            return w
        w["date"] = _naive(w["date"])
        return w.sort_values("date").reset_index(drop=True)

    @cached_property
    def results(self) -> pd.DataFrame:
        r = self._get("session_result")
        if r.empty:
            return pd.DataFrame()
        r = r.merge(self.drivers[["driver_number", "code", "name", "team", "colour"]], on="driver_number", how="left")
        r["status"] = np.select([r["dsq"].fillna(False), r["dns"].fillna(False), r["dnf"].fillna(False)],
                                ["DSQ", "DNS", "DNF"], "Finished")
        r["position"] = pd.to_numeric(r["position"], errors="coerce")   # some feeds mix in "NC"/"DQ" text
        return r.sort_values("position", na_position="last").reset_index(drop=True)

    @cached_property
    def intervals(self) -> pd.DataFrame:
        if not self.ref.is_race:
            return pd.DataFrame()
        iv = self._get("intervals")
        if iv.empty:
            return iv
        iv["date"] = _naive(iv["date"])
        for c in ("interval", "gap_to_leader"):
            iv[c] = pd.to_numeric(iv[c], errors="coerce")     # "+1 LAP" strings become NaN
        return iv

    @cached_property
    def overtakes(self) -> pd.DataFrame:
        if not self.ref.is_race:
            return pd.DataFrame()
        o = self._get("overtakes")
        if o.empty:
            return o
        o["date"] = _naive(o["date"])
        o["overtaker"] = o["overtaking_driver_number"].map(self.code)
        o["overtaken"] = o["overtaken_driver_number"].map(self.code)
        return o

    @cached_property
    def grid(self) -> pd.DataFrame:
        """Starting grid for a race (published on the matching qualifying session)."""
        if not self.ref.is_race:
            return pd.DataFrame()
        quali_name = "Sprint Qualifying" if self.ref.name == "Sprint" else "Qualifying"
        try:
            q = catalog.find(self.ref.year, self.ref.round, quali_name)
        except LookupError:
            return pd.DataFrame()
        g = pd.DataFrame(store.get("starting_grid", session_key=q.key))
        if g.empty:
            return g
        return g[["driver_number", "position"]].rename(columns={"position": "grid"})

    # ------------------------------------------------------------------ helpers
    def best_laps(self) -> pd.DataFrame:
        """Each driver's fastest timed lap."""
        L = self.laps.dropna(subset=["lap_time_s"])
        if L.empty:
            return L
        return L.loc[L.groupby("driver_number")["lap_time_s"].idxmin()].sort_values("lap_time_s").reset_index(drop=True)

    def finishing_order(self) -> list[str]:
        if len(self.results):
            return [c for c in self.results["code"].tolist() if isinstance(c, str)]
        return self.best_laps()["code"].tolist()


_load_lock = threading.Lock()


_sessions: "OrderedDict[int, Session]" = OrderedDict()


def load(session_key: int) -> Session:
    """One Session object per key, so its loaded data is shared; replaced while the race is still settling."""
    key = int(session_key)
    with _load_lock:
        ses = _sessions.get(key)
        if ses is None or not freshness.is_current(ses.loaded_at, ses.ref):
            ses = Session(catalog.by_key(key))
            _sessions[key] = ses
        _sessions.move_to_end(key)
        while len(_sessions) > 24:
            _sessions.popitem(last=False)
        return ses


def load_ref(ref: SessionRef) -> Session:
    return load(ref.key)
