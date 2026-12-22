"""Understanding a question without a language model.

A question is reduced to an *intent* (what analysis to run) and *entities* (season, Grand Prix,
session, drivers, teams, lap numbers). Both come from the app's own data: the driver and team
names are the season's real entry list, the Grands Prix are the season's real calendar. Anything
not mentioned is carried over from the conversation so follow-ups like "and Hamilton?" work.
"""
from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field

import pandas as pd

from ..config import SETTINGS
from ..data import catalog
from ..data.catalog import fold
from ..data.session import load

# --------------------------------------------------------------------------- intents
# (intent, weight, patterns). Patterns are regexes over the folded question.
INTENTS: list[tuple[str, float, list[str]]] = [
    ("help", 3, [r"^(hi|hello|hey)\b", r"\bwhat can you\b", r"\bhelp\b", r"\bhow do i use\b", r"\bwhat do you know\b"]),
    ("report", 4, [r"\breport\b", r"\bfull (analysis|breakdown|debrief)\b", r"\bdebrief\b", r"\beverything about\b", r"\bdeep dive\b"]),
    ("strategy_cost", 4, [r"\bwhy did\b.*\b(lose|lost|finish|beat|behind|slow)",
                          r"\bhow (did|was|were|come)\b.*\b(ahead of|in front of|beat|faster than|quicker than|outscored?)\b",
                          r"\b(finish(ed)?|end(ed)?) (up )?(ahead of|in front of)\b", r"\bcost\b.*\btime\b", r"\bstrategy cost\b",
                          r"\bshould (he|they|[a-z]+) have (pitted|stopped)\b", r"\b(wrong|bad|better|optimal|best) (strategy|call|plan)\b",
                          r"\bundercut\b", r"\bovercut\b", r"\bwhere did\b.*\blose\b", r"\bexplain\b.*\b(gap|loss|result)\b",
                          r"\bhow much time\b", r"\btime lost\b"]),
    ("scorecard", 3, [r"\bscorecard\b", r"\bwho got (the )?strategy (right|wrong)\b", r"\bstrategy calls\b", r"\bbest strateg(y|ies)\b.*\b(field|everyone|all)\b",
                      r"\b(best|worst) strategy\b"]),
    ("degradation", 3, [r"\bdeg(radation)?\b", r"\btyre wear\b", r"\btire wear\b", r"\bwear\b", r"\btyre life\b", r"\bdrop ?off\b", r"\bcliff\b",
                        r"\bhow (fast|quickly) .*tyres?\b", r"\bgraining\b", r"\bblister"]),
    ("confounders", 3, [r"\bfuel\b", r"\btrack evolution\b", r"\bdirty air\b", r"\btraffic\b", r"\bconfound"]),
    ("pit_losses", 3, [r"\bpit (stop )?loss\b", r"\bpit lane time\b", r"\bcost of (a )?pit", r"\btime (lost )?in the pits?\b",
                       r"\bhow long .*pit", r"\bpit ?stop (time|cost)s?\b"]),
    ("strategy", 2, [r"\bstrateg(y|ies)\b", r"\bstints?\b", r"\bcompounds?\b", r"\bpit ?stops?\b", r"\bpitted\b", r"\btyres?\b", r"\btires?\b",
                     r"\bone[- ]stop\b", r"\btwo[- ]stop\b", r"\bfastest pit\b"]),
    ("telemetry", 3, [r"\btelemetry\b", r"\btraces?\b", r"\bthrottle\b", r"\bbrak(e|ing)\b", r"\bspeed trace\b", r"\bonboard\b", r"\bgears?\b",
                      r"\brpm\b", r"\bmini ?sectors?\b", r"\bwhere (was|is) .* (faster|quicker)\b", r"\bcompare (the )?laps?\b",
                      r"\bcorner(s|ing)?\b", r"\bdominance\b", r"\btrack map\b", r"\bdelta\b"]),
    ("fastest", 3, [r"\bfastest laps?\b", r"\btop speeds?\b", r"\bspeed traps?\b", r"\bsectors?\b", r"\bideal lap\b", r"\bpurple\b", r"\bquickest lap\b"]),
    ("positions", 3, [r"\bpositions?\b.*\b(chart|lap by lap|change|changes)\b", r"\blap[- ]by[- ]lap\b", r"\brunning order\b",
                      r"\bposition chart\b", r"\bpositions\b"]),
    ("gaps", 3, [r"\bgaps?\b", r"\bintervals?\b", r"\brace history\b", r"\bbattle\b", r"\bhow far (ahead|behind)\b", r"\bfight\b", r"\bclose (was|were)\b"]),
    ("pace", 3, [r"\bpace\b", r"\blap times?\b", r"\bconsisten(t|cy)\b", r"\bquickest (car|driver)\b", r"\bfastest (car|driver)\b", r"\bspeed in the race\b"]),
    ("overtakes", 3, [r"\bovertak", r"\bpass(es|ed|ing)?\b", r"\bplaces gained\b", r"\bpositions gained\b", r"\bmoves?\b", r"\bgained the most\b",
                      r"\bbiggest (climber|mover)\b"]),
    ("race_control", 3, [r"\bpenalt", r"\brace control\b", r"\bflags?\b", r"\bsafety car\b", r"\bvsc\b", r"\bred flag\b", r"\binvestigat",
                         r"\btrack limits\b", r"\bdeleted\b", r"\bincidents?\b", r"\bcrash", r"\bstewards?\b"]),
    ("weather", 3, [r"\bweather\b", r"\brain(ing|ed|y)?\b", r"\btemperatures?\b", r"\bwind\b", r"\bhumid", r"\bhot\b", r"\bwet\b"]),
    ("quali", 3, [r"\bpole\b", r"\bqualif", r"\bquali\b", r"\bq[123]\b", r"\bgrid\b", r"\bshootout\b"]),
    ("practice", 3, [r"\bpractice\b", r"\bfp[123]\b", r"\blong[- ]runs?\b", r"\bfriday\b"]),
    ("standings", 3, [r"\bstandings?\b", r"\bchampionship\b", r"\bpoints?\b", r"\btitle\b", r"\bleading the\b", r"\bconstructors?\b"]),
    ("driver_race", 0, []),
    ("driver_compare", 0, []),
    ("team_compare", 4, [r"\bteams? (battle|comparison|fight)\b", r"\bconstructors? (battle|fight)\b"]),
    ("teammates", 4, [r"\bteam ?mates?\b", r"\bhead[- ]to[- ]head\b", r"\bh2h\b", r"\bintra[- ]team\b"]),
    ("driver_season", 3, [r"\bseason\b", r"\bthis year\b", r"\bso far\b", r"\bcareer\b", r"\bform\b"]),
    ("tyre_season", 4, [r"\b(which|what) (track|circuit)s?\b.*\b(tyres?|wear|deg)", r"\bwear\b.*\b(circuits?|tracks?|season)\b",
                        r"\b(circuits?|tracks?)\b.*\b(hardest|toughest|easiest)\b.*\btyres?\b", r"\btyre season\b"]),
    ("overview", 2, [r"\bwho won\b", r"\bwinner\b", r"\bwin\b", r"\bresults?\b", r"\bwhat happened\b", r"\bsummary\b", r"\brecap\b", r"\bpodium\b",
                     r"\bclassification\b", r"\bfinish(ed)?\b", r"\bhow did\b.*\b(go|do)\b", r"\boverview\b"]),
    ("stewards", 5, [r"\bstewards?\b", r"\bwhy (was|were|did|is)\b.*\b(penali[sz]ed|penalty|punished|reprimanded|disqualified|investigated)",
                     r"\bright of review\b", r"\bappeal(ed|s)?\b", r"\bcontrovers", r"\bprecedent", r"\b(fair|unfair|harsh|lenient|consistent|inconsistent)\b",
                     r"\b(decision|verdict|ruling)s?\b"]),
    ("rules", 4, [r"\brules?\b", r"\brule ?books?\b", r"\bregulations?\b", r"\barticle\s+[a-f]?\d", r"\b(allowed|legal|illegal|permitted|banned|mandatory)\b",
                  r"\bwhat happens (if|when)\b", r"\bhow many (power units|engines|tyres|tires|sets|gearboxes)\b", r"\b(cost|budget) cap\b",
                  r"\bparc ferm", r"\bsporting code\b", r"\bminimum weight\b", r"\bpenalty for\b", r"\bis it (legal|allowed)\b",
                  r"\bcan (a|the) (driver|team|car)\b"]),
    ("knowledge", 3, [r"^who (is|was|are|were)\b(?! (on|the|leading|ahead|behind|faster|slower|quicker|first|second|third|last|in|at|p\d))", r"\bwho owns\b", r"\bowner(ship)?\b", r"\bteam principal\b", r"\bhistory of\b",
                      r"\bfounded\b", r"\bsponsor", r"\bbusiness\b", r"\bcontracts?\b", r"\bsalar(y|ies)\b", r"\bliberty media\b",
                      r"\bconcorde\b", r"\bdomenicali\b", r"\bben sulayem\b", r"\bbiography\b", r"\bjoin(ed|ing)? (the )?(sport|grid|f1)\b",
                      r"\b(revenue|money|prize|commercial|broadcast)", r"\bwhy did .* (leave|join|sign|sack|fire)"]),
]

SEASON_INTENTS = {"standings", "teammates", "driver_season", "tyre_season"}
KNOWLEDGE_INTENTS = {"stewards", "rules", "knowledge"}
NEEDS_DRIVER = {"strategy_cost", "telemetry", "driver_season"}
INTENT_SESSION = {"quali": "Qualifying", "practice": "Practice 2"}

SESSION_WORDS = [
    (r"\bsprint (quali(fying)?|shootout)\b|\bsq\b", "Sprint Qualifying"),
    (r"\bsprint\b", "Sprint"),
    (r"\b(fp1|practice 1|first practice)\b", "Practice 1"),
    (r"\b(fp2|practice 2|second practice)\b", "Practice 2"),
    (r"\b(fp3|practice 3|third practice)\b", "Practice 3"),
    (r"\b(qualifying|quali|q1|q2|q3|pole)\b", "Qualifying"),
    (r"\b(race|grand prix|gp|sunday)\b", "Race"),
]

TEAM_ALIASES = {"red bull": "Red Bull", "redbull": "Red Bull", "rbr": "Red Bull", "racing bulls": "Racing Bulls", "vcarb": "Racing Bulls",
                "mercedes": "Mercedes", "merc": "Mercedes", "ferrari": "Ferrari", "scuderia": "Ferrari", "mclaren": "McLaren",
                "aston": "Aston Martin", "aston martin": "Aston Martin", "alpine": "Alpine", "williams": "Williams", "haas": "Haas",
                "sauber": "Audi", "audi": "Audi", "cadillac": "Cadillac"}


@dataclass
class Query:
    text: str
    intent: str = "unknown"
    score: float = 0.0
    year: int | None = None
    round: int | None = None
    session: str | None = None
    drivers: list[str] = field(default_factory=list)
    teams: list[str] = field(default_factory=list)
    laps: list[int] = field(default_factory=list)
    latest: bool = False
    explicit: set = field(default_factory=set)      # which entities the user actually named

    def to_dict(self) -> dict:
        return {"intent": self.intent, "year": self.year, "round": self.round, "session": self.session,
                "drivers": self.drivers, "teams": self.teams, "laps": self.laps}


# --------------------------------------------------------------------------- roster
def roster(year: int) -> pd.DataFrame:
    """Everyone who drove in a race session that season, with name variants for matching."""
    return _roster(year, len(catalog.completed(year)))       # rebuilt when another session has finished


@functools.lru_cache(maxsize=4)
def _roster(year: int, _sessions: int) -> pd.DataFrame:
    s = catalog.completed(year)
    s = s[s["session_name"] == "Race"] if len(s) else s
    frames = []
    for key in s["session_key"].tail(6):              # the latest entry list covers mid-season changes
        frames.append(load(int(key)).drivers)
    if not frames:
        return pd.DataFrame(columns=["code", "name", "first_name", "last_name", "team", "driver_number"])
    r = pd.concat(frames).drop_duplicates("code", keep="last")
    return r[r["code"].notna()].reset_index(drop=True)


def _driver_patterns(year: int) -> list[tuple[re.Pattern, str]]:
    pats = []
    for r in roster(year).itertuples():
        variants = {fold(r.last_name), fold(r.name)} if isinstance(r.last_name, str) else {fold(r.name)}
        if isinstance(r.first_name, str) and len(r.first_name) > 3:
            variants.add(fold(r.first_name))
        for v in variants:
            if v:
                pats.append((re.compile(rf"\b{re.escape(v)}('s)?\b"), r.code))
        pats.append((re.compile(rf"\b{r.code.lower()}\b"), r.code))
    # "kimi" etc. are already first names; nicknames people actually use:
    extra = {"checo": "PER", "max": "VER", "lewis": "HAM", "charles": "LEC", "lando": "NOR", "oscar": "PIA", "george": "RUS",
             "nando": "ALO", "fernando": "ALO", "kimi": "ANT", "carlos": "SAI", "seb": "VET"}
    codes = set(roster(year)["code"])
    for nick, code in extra.items():
        if code in codes:
            pats.append((re.compile(rf"\b{nick}\b"), code))
    return pats


# --------------------------------------------------------------------------- parse
def parse(text: str, context: Query | None = None, default_year: int | None = None) -> Query:
    t = fold(text)
    q = Query(text=text)
    default_year = default_year or SETTINGS.default_year

    m = re.search(r"\b(20[12]\d)\b", t)
    if m:
        q.year = int(m.group(1))
        q.explicit.add("year")
    # A season without timing data ("who won in 2021?") is answered once, not carried into the next question.
    year = q.year or (context.year if context and context.year in SETTINGS.seasons else default_year)

    # Intent scores
    scores: dict[str, float] = {}
    for name, w, pats in INTENTS:
        hits = sum(1 for p in pats if re.search(p, t))
        if hits:
            scores[name] = w * hits
    if scores:
        q.intent, q.score = max(scores.items(), key=lambda kv: kv[1])

    # Session
    for pat, name in SESSION_WORDS:
        if re.search(pat, t):
            q.session = name
            q.explicit.add("session")
            break

    # Grand Prix
    if re.search(r"\b(last|latest|most recent|previous)\b.*\b(race|gp|grand prix|weekend|round)\b|\byesterday\b|\blast weekend\b|\bmost recent\b", t):
        q.latest = True
        q.explicit.add("gp")
    m = re.search(r"\b(round|rd|r)\s?(\d{1,2})\b", t)
    if m:
        q.round = int(m.group(2))
        q.explicit.add("gp")
    elif not q.latest:
        try:
            rnd = catalog.match_gp(t, year)
        except Exception:  # noqa: BLE001 - calendar unavailable: fall back to context
            rnd = None
        if rnd:
            q.round = rnd
            q.explicit.add("gp")

    # Drivers and teams
    try:
        pats = _driver_patterns(year)
    except Exception:  # noqa: BLE001
        pats = []
    found = []
    for pat, code in pats:
        for mm in pat.finditer(t):
            found.append((mm.start(), code))
    q.drivers = list(dict.fromkeys(code for _, code in sorted(found)))
    t_teams = re.sub(r"\bred bull ring\b", "spielberg", t)          # the Austrian circuit, not the team
    hits = []
    for alias, team in sorted(TEAM_ALIASES.items(), key=lambda kv: -len(kv[0])):
        for mm in re.finditer(rf"\b{re.escape(alias)}\b", t_teams):
            hits.append((mm.start(), team))
    q.teams = list(dict.fromkeys(team for _, team in sorted(hits)))
    if q.drivers:
        q.explicit.add("drivers")

    m = re.findall(r"\blaps? (\d{1,2})\b", t)
    q.laps = [int(x) for x in m]

    if q.intent == "unknown" and context is not None and context.intent not in ("unknown", "help", "report") \
            and q.explicit & {"drivers", "gp", "session", "year"}:
        # "and Hamilton?" / "what about Singapore?" -> the same analysis with a new subject
        q.intent, q.score = context.intent, 1.0
    _resolve_intent(q, t)
    _inherit(q, context, year)
    return q


def _resolve_intent(q: Query, t: str) -> None:
    """Tie-breaks that keywords alone get wrong."""
    if q.intent in KNOWLEDGE_INTENTS:
        return
    if q.teams and not q.drivers and q.intent in ("unknown", "overview", "strategy_cost", "scorecard") \
            and not re.search(r"\b(season|this year|so far|championship|standings)\b", t):
        q.intent = "team_compare"            # "How did McLaren finish ahead of Ferrari?", "How did Ferrari do in Monza?"
        return
    if len(q.teams) >= 2 and not q.drivers and q.intent in ("quali", "practice") and re.search(r"\b(vs|versus|against|compared?|beat|ahead)\b", t):
        q.intent = "team_compare"            # "Red Bull vs Mercedes in qualifying"
        return
    if q.intent in ("unknown", "overview") and len(q.drivers) == 1 and not q.teams \
            and not re.search(r"\b(who won|winner|results|podium|classification|standings)\b", t):
        q.intent = "driver_race"             # "How did Verstappen do at the Red Bull Ring?"
        return
    if q.intent in ("unknown", "overview", "quali", "practice") and len(q.drivers) == 2 and re.search(r"\b(vs|versus|against|compared?)\b", t):
        if q.laps or q.session in ("Qualifying", "Sprint Qualifying") or (q.session and q.session.startswith("Practice")):
            q.intent = "telemetry"
        else:
            q.intent = "driver_compare"
    if q.intent == "unknown":
        if q.drivers and len(q.drivers) == 2 and q.session in ("Qualifying", "Sprint Qualifying"):
            q.intent = "telemetry"
        elif q.drivers and not ("gp" in q.explicit):
            q.intent = "driver_season"
        elif "gp" in q.explicit or "session" in q.explicit:
            q.intent = {"Qualifying": "quali", "Sprint Qualifying": "quali", "Practice 1": "practice",
                        "Practice 2": "practice", "Practice 3": "practice"}.get(q.session, "overview")
    if q.intent == "strategy" and re.search(r"\bwhy\b", t):
        q.intent = "strategy_cost"
    if q.intent == "overview" and q.session in ("Qualifying", "Sprint Qualifying"):
        q.intent = "quali"
    if q.intent == "overview" and q.session and q.session.startswith("Practice"):
        q.intent = "practice"
    if q.intent in ("pace", "fastest", "telemetry", "strategy", "positions") and q.session is None and re.search(r"\blong[- ]run", t):
        q.intent = "practice"
    if q.intent == "standings" and re.search(r"\bconstructors?|teams?\b", t):
        q.teams = q.teams or []
    if q.intent == "driver_season" and not q.drivers and q.teams:
        q.intent = "teammates"


def _inherit(q: Query, ctx: Query | None, year: int) -> None:
    q.year = year
    if ctx is None:
        return
    new_gp = "gp" in q.explicit
    if not new_gp and ctx.round is not None and not q.latest:
        q.round = ctx.round
        if "session" not in q.explicit and q.intent not in INTENT_SESSION:
            q.session = ctx.session
    if not q.teams and ctx.teams and not q.drivers and q.intent in ("team_compare", "pace", "strategy", "gaps", "positions"):
        q.teams = list(ctx.teams)
    if not q.drivers and ctx.drivers:
        pronoun = re.search(r"\b(he|his|him|they|them|their|she|her)\b", fold(q.text))
        if pronoun or q.intent in NEEDS_DRIVER or q.intent == "unknown":
            q.drivers = list(ctx.drivers)


def session_for(q: Query) -> str:
    if q.session:
        return q.session
    if q.intent in INTENT_SESSION:
        return INTENT_SESSION[q.intent]
    if q.intent == "telemetry":
        return "Race" if q.laps else "Qualifying"
    return "Race"
