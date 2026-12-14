COMPOUNDS = ("SOFT", "MEDIUM", "HARD")
NEXT_COMPOUND = {"SOFT": "HARD", "MEDIUM": "HARD", "HARD": "MEDIUM"}
FUEL_S_PER_LAP = 0.035     # lap-time gain per lap from burning fuel (s); tune per circuit
SIGMA = 0.45               # clean-lap noise (s) used in the Bayesian update
SC_PIT_FACTOR = 0.5        # pit loss multiplier under SC/VSC
DEFAULT_PRIORS = {
    "slopes": {"SOFT": [0.10, 0.04], "MEDIUM": [0.065, 0.03], "HARD": [0.045, 0.025]},  # [mean, sd] s per lap of tyre age
    "offsets": {"SOFT": -0.6, "MEDIUM": 0.0, "HARD": 0.5},                               # s per lap vs MEDIUM
    "typical_stint": {"SOFT": 16, "MEDIUM": 24, "HARD": 32},
    "pit_loss": 21.0,
    "p_sc": 0.4,
}
VSC_PIT_FACTOR = 0.65
HAZARD = {"safety_car": 0.012, "vsc": 0.010, "red_flag": 0.002}   # per-lap probability, overwritten by history
