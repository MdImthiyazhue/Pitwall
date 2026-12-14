"""Season-specific technical facts that change how lap times should be read.

Every number here is an *input assumption* to the analysis, so each one carries
its source and how sure we are about it. Change a value here, not in the code
that uses it.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SeasonRules:
    year: int
    era: str
    min_car_mass_kg: float            # without fuel, with driver
    race_fuel_kg: float               # typical fuel load at the start of a race
    race_fuel_note: str
    mass_sensitivity_s_per_kg: float  # lap time lost per kg, on a ~90 s lap
    dry_compounds: tuple[str, ...]    # Pirelli range for the season (C-numbers)
    tyre_notes: str
    following_notes: str              # what changes when a car follows another
    power_unit_notes: str
    min_dry_compounds_in_race: int = 2  # Sporting Regs: must use two dry specs (if no wet running)
    extra: dict = field(default_factory=dict)


_GROUND_EFFECT = dict(
    era="Ground-effect era (2022-2025)",
    min_car_mass_kg=798.0,
    race_fuel_kg=105.0,
    race_fuel_note=("Max 110 kg race fuel; teams usually start slightly under it. "
                    "Mass-flow limit 100 kg/h."),
    mass_sensitivity_s_per_kg=0.033,
    tyre_notes="18-inch Pirelli; C1-C5 (C6 added in 2025).",
    following_notes="DRS within 1 s at detection points; ground-effect floors reduced but did not remove dirty-air loss.",
    power_unit_notes="1.6 L V6 turbo hybrid with MGU-K (120 kW) and MGU-H.",
)

SEASONS: dict[int, SeasonRules] = {
    2023: SeasonRules(year=2023, dry_compounds=("C1", "C2", "C3", "C4", "C5"), **_GROUND_EFFECT),
    2024: SeasonRules(year=2024, dry_compounds=("C1", "C2", "C3", "C4", "C5"), **_GROUND_EFFECT),
    2025: SeasonRules(year=2025, dry_compounds=("C1", "C2", "C3", "C4", "C5", "C6"),
                      **{**_GROUND_EFFECT, "min_car_mass_kg": 800.0}),
    2026: SeasonRules(
        year=2026,
        era="2026 regulations (active aero, 50/50 hybrid, sustainable fuel)",
        min_car_mass_kg=768.0,
        race_fuel_kg=70.0,
        race_fuel_note=("Fuel is now limited by energy flow (3000 MJ/h, roughly 75 kg/h by mass), "
                        "not mass. ~70 kg race fuel is a press estimate, not an official figure: "
                        "the analysis also estimates the fuel effect from the data and reports both."),
        mass_sensitivity_s_per_kg=0.033,
        dry_compounds=("C1", "C2", "C3", "C4", "C5"),
        tyre_notes=("18-inch Pirelli, fronts 25 mm and rears 30 mm narrower than 2025; C6 dropped. "
                    "Built to team downforce estimates; about 70% of 2026 races were one-stops."),
        following_notes=("DRS removed. Overtake Mode gives the car within 1 s of the one ahead extra "
                         "electrical energy, so a following car can be faster on straights while still "
                         "losing grip in corners. Active aero switches between Corner and Straight mode."),
        power_unit_notes=("MGU-H removed, MGU-K raised to 350 kW, about half the power is electric. "
                          "Energy harvesting and deployment (clipping, super clipping) adds lap-to-lap "
                          "noise that is not tyre wear."),
    ),
}


def rules_for(year: int) -> SeasonRules:
    """Rules for a season; unknown years fall back to the nearest known one."""
    if year in SEASONS:
        return SEASONS[year]
    nearest = min(SEASONS, key=lambda y: abs(y - year))
    return SEASONS[nearest]
