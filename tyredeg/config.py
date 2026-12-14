"""Analysis settings. All thresholds that decide whether a lap is 'clean' live here."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
REPORT_DIR = ROOT / "reports"

DRY_COMPOUNDS = ("SOFT", "MEDIUM", "HARD")
# Above this share of wet laps the track is drying (or wetting) under the cars, which changes lap
# times far more than tyre wear does; slick wear rates from such races are not comparable.
WET_RACE_SHARE = 0.20
WET_COMPOUNDS = ("INTERMEDIATE", "WET")
COMPOUND_COLOURS = {
    "SOFT": "#E8002D", "MEDIUM": "#FFD12E", "HARD": "#D9D9D9",
    "INTERMEDIATE": "#43B02A", "WET": "#0067AD", "UNKNOWN": "#888888",
}


@dataclass(frozen=True)
class CleaningConfig:
    # Following another car. Below `close_s` a 2026 car is also eligible for Overtake Mode.
    close_follow_s: float = 1.0
    dirty_air_s: float = 2.0
    # Laps 1..opening_laps: standing start, bunched field, Overtake Mode/DRS not yet enabled.
    opening_laps: int = 3
    # Laps after a safety car / VSC / red flag ends: tyres and brakes are cold, field is bunched.
    laps_after_neutralisation: int = 2
    # The first full lap on a new set is still warming the tyre (graining/warm-up phase).
    warmup_laps: int = 1
    # Robust outlier rule on fuel-corrected time inside a stint (in MADs).
    outlier_mad: float = 3.5
    # Any lap this much slower than the driver's median clean lap is a mistake or incident.
    slow_lap_s: float = 5.0
    min_stint_laps_for_fit: int = 6


@dataclass(frozen=True)
class ModelConfig:
    bootstrap: int = 400
    seed: int = 7
    # Fuel/track-evolution estimate is trusted only inside this multiple of the physics value.
    fuel_estimate_bounds: tuple[float, float] = (0.4, 2.5)
    cliff_min_laps: int = 12
    cliff_min_gain: float = 1.25  # slope after break must be this many times the slope before


CLEANING = CleaningConfig()
MODEL = ModelConfig()
