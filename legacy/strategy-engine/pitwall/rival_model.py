"""Learned rival behaviour: P(driver pits next lap | tyre age, compound, stops, race phase, SC/VSC/red active).
Replaces the hand-tuned heuristic once trained on real races. Gradient-boosted trees (same family as XGBoost)."""
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

CODE = {"SOFT": 0, "MEDIUM": 1, "HARD": 2}
FEATS = ["age", "comp", "stops", "frac", "left", "sc"]


def dataset(df):
    d = df.sort_values(["Driver", "LapNumber"]).copy()
    d["_p"] = d["PitInTime"].notna().astype(float)
    d["_s"] = d["TrackStatus"].astype(str).str.contains("[4567]").astype(float)
    g = d.groupby("Driver")
    d["y"] = g["_p"].shift(-1)
    d["sc"] = g["_s"].shift(-1)
    d["age"] = d["TyreLife"]
    d["comp"] = d["Compound"].map(CODE).fillna(-1)
    d["stops"] = d["Stint"] - 1
    d["frac"] = d["LapNumber"] / d["total_laps"]
    d["left"] = d["total_laps"] - d["LapNumber"]
    d = d.dropna(subset=["y", "sc", "age"])
    return d[FEATS], d["y"].astype(int)


class RivalPitModel:
    def fit(self, frames):
        parts = [dataset(f) for f in frames]
        X, y = pd.concat([p[0] for p in parts]), pd.concat([p[1] for p in parts])
        if y.sum() < 10:
            raise ValueError("Not enough pit events to train on.")
        self.clf = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.08, max_iter=150, l2_regularization=1.0, random_state=0).fit(X, y)
        return self

    def predict(self, age, compound, stops, lap, N, sc):
        x = pd.DataFrame([[age, CODE.get(compound, -1), stops, lap / N, N - lap, float(sc)]], columns=FEATS)
        return float(min(0.97, self.clf.predict_proba(x)[0, 1]))

    def save(self, path):
        joblib.dump(self, path)


def load(path):
    try:
        return joblib.load(path)
    except Exception:
        return None
