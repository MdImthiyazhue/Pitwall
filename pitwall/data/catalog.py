"""Which Grands Prix and sessions exist, and finding one from loose text ("Monza quali")."""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

import pandas as pd

from ..config import FIRST_SEASON, SETTINGS
from . import store

# Names people use for a race that are not in the official data.
ALIASES = {
    "monza": "italian", "imola": "emilia", "silverstone": "british", "spa": "belgian", "francorchamps": "belgian",
    "cota": "united states", "austin": "united states", "usa": "united states", "us": "united states",
    "interlagos": "sao paulo", "brazil": "sao paulo", "brazilian": "sao paulo", "suzuka": "japanese",
    "japan": "japanese", "baku": "azerbaijan", "marina bay": "singapore", "zandvoort": "dutch",
    "netherlands": "dutch", "yas marina": "abu dhabi", "yas": "abu dhabi", "lusail": "qatar",
    "jeddah": "saudi", "saudi arabia": "saudi", "sakhir": "bahrain", "albert park": "australian",
    "melbourne": "australian", "australia": "australian", "shanghai": "chinese", "china": "chinese",
    "montreal": "canadian", "canada": "canadian", "red bull ring": "austrian", "spielberg": "austrian",
    "austria": "austrian", "hungaroring": "hungarian", "hungary": "hungarian", "budapest": "hungarian",
    "vegas": "las vegas", "mexico": "mexico city", "hermanos rodriguez": "mexico city", "catalunya": "barcelona",
    "montmelo": "barcelona", "madrid": "spanish", "madring": "spanish", "spain": "spanish", "italy": "italian",
    "britain": "british", "uk": "british", "belgium": "belgian", "monte carlo": "monaco", "miami": "miami",
    "malaysia": "kuala lumpur", "sepang": "kuala lumpur",
}


def fold(text: str) -> str:
    """Lower-case, accents removed (São Paulo -> sao paulo)."""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t.lower()).strip()


@dataclass(frozen=True)
class SessionRef:
    key: int
    meeting_key: int
    year: int
    round: int
    gp: str                 # "Australian Grand Prix"
    name: str               # "Race", "Qualifying", "Practice 2", ...
    type: str               # "Race", "Qualifying", "Practice"
    location: str
    country: str
    circuit: str
    date_start: pd.Timestamp
    date_end: pd.Timestamp

    @property
    def label(self) -> str:
        return f"{self.year} {self.gp} · {self.name}"

    @property
    def is_race(self) -> bool:
        return self.name in ("Race", "Sprint")

    @property
    def is_quali(self) -> bool:
        return self.name in ("Qualifying", "Sprint Qualifying", "Sprint Shootout")

    @property
    def finished(self) -> bool:
        return pd.Timestamp.now(tz="UTC").tz_localize(None) > self.date_end + pd.Timedelta(hours=1)

    def to_dict(self) -> dict:
        return {"key": self.key, "meeting_key": self.meeting_key, "year": self.year, "round": self.round,
                "gp": self.gp, "name": self.name, "type": self.type, "location": self.location,
                "country": self.country, "circuit": self.circuit, "date": self.date_start.isoformat(),
                "label": self.label}


def _naive(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, format="ISO8601").dt.tz_localize(None)


def season(year: int) -> pd.DataFrame:
    """Every session of a season with its Grand Prix name and round number."""
    sessions = pd.DataFrame(store.get("sessions", ttl_s=6 * 3600, year=year))
    if sessions.empty:
        return sessions
    meetings = pd.DataFrame(store.get("meetings", ttl_s=6 * 3600, year=year))
    sessions = sessions[~sessions.get("is_cancelled", pd.Series(False, index=sessions.index)).fillna(False).astype(bool)]
    names = meetings.set_index("meeting_key")["meeting_name"] if len(meetings) else pd.Series(dtype=str)
    s = sessions.assign(gp=sessions["meeting_key"].map(names).fillna(sessions["country_name"] + " Grand Prix"))
    s["date_start"], s["date_end"] = _naive(s["date_start"]), _naive(s["date_end"])
    s = s[~s["gp"].str.contains("Testing", case=False)]
    order = s.groupby("meeting_key")["date_start"].min().sort_values()
    s["round"] = s["meeting_key"].map({k: i + 1 for i, k in enumerate(order.index)})
    return s.sort_values("date_start").reset_index(drop=True)


def _ref(r: pd.Series) -> SessionRef:
    return SessionRef(int(r["session_key"]), int(r["meeting_key"]), int(r["year"]), int(r["round"]), str(r["gp"]),
                      str(r["session_name"]), str(r["session_type"]), str(r["location"]), str(r["country_name"]),
                      str(r["circuit_short_name"]), r["date_start"], r["date_end"])


def completed(year: int) -> pd.DataFrame:
    s = season(year)
    if s.empty:
        return s
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    return s[s["date_end"] + pd.Timedelta(hours=1) < now]


def grands_prix(year: int) -> list[dict]:
    """One entry per Grand Prix with its finished sessions (for pickers in the UI)."""
    s = completed(year)
    out = []
    for (rnd, mk), g in s.groupby(["round", "meeting_key"]):
        g = g.sort_values("date_start")
        out.append({"round": int(rnd), "meeting_key": int(mk), "gp": g["gp"].iat[0], "location": g["location"].iat[0],
                    "country": g["country_name"].iat[0], "date": g["date_start"].iat[-1].isoformat(),
                    "sessions": [{"key": int(r.session_key), "name": r.session_name} for r in g.itertuples()]})
    return out


def by_key(session_key: int, year: int | None = None) -> SessionRef:
    years = [year] if year else SETTINGS.seasons
    for y in years:
        s = season(y)
        hit = s[s["session_key"] == int(session_key)] if len(s) else s
        if len(hit):
            return _ref(hit.iloc[0])
    raise LookupError(f"Unknown session {session_key}")


def match_gp(text: str, year: int) -> int | None:
    """Round number of the Grand Prix named in free text, or None."""
    s = season(year)
    if s.empty:
        return None
    t = fold(text)
    gps = s.drop_duplicates("meeting_key")
    for alias, target in sorted(ALIASES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(alias)}\b", t):
            hit = gps[gps["gp"].map(fold).str.contains(target) | gps["location"].map(fold).str.contains(target)]
            if len(hit):
                return int(hit["round"].iat[0])
    for _, r in gps.iterrows():
        names = {fold(r["gp"]).replace(" grand prix", ""), fold(r["location"]), fold(r["country_name"]),
                 fold(r["circuit_short_name"])}
        if any(n and re.search(rf"\b{re.escape(n)}\b", t) for n in names):
            return int(r["round"])
    words = re.findall(r"[a-z]{4,}", t)
    vocab = {fold(r["gp"]).split()[0]: int(r["round"]) for _, r in gps.iterrows()}
    for w in words:
        close = difflib.get_close_matches(w, list(vocab), n=1, cutoff=0.85)
        if close:
            return vocab[close[0]]
    return None


def find(year: int, round_: int | None = None, name: str = "Race") -> SessionRef:
    """A finished session; the latest finished one of that kind if no round is given."""
    s = completed(year)
    if s.empty:
        raise LookupError(f"Pitwall's timing data starts in {FIRST_SEASON}, so there are no {year} sessions." if year < FIRST_SEASON
                          else f"No finished sessions for {year} yet.")
    want = s[s["session_name"] == name]
    if round_ is not None:
        want = want[want["round"] == round_]
        if want.empty:
            avail = ", ".join(s[s["round"] == round_]["session_name"].unique()) or "none finished yet"
            raise LookupError(f"Round {round_} of {year} has no finished '{name}' session (available: {avail}).")
    if want.empty:
        raise LookupError(f"No finished '{name}' session in {year}")
    return _ref(want.sort_values("date_start").iloc[-1])


def latest_race(year: int) -> SessionRef:
    return find(year, None, "Race")
