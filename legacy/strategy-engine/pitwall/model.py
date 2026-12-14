"""Bayesian tyre degradation: one normal posterior over the wear slope (s/lap) per compound."""
from dataclasses import dataclass
import numpy as np
from .config import COMPOUNDS, DEFAULT_PRIORS, SIGMA


@dataclass
class Posterior:
    mean: float
    prec: float
    n_laps: int = 0

    @property
    def sd(self):
        return self.prec ** -0.5


class DegModel:
    def __init__(self, priors=None, sigma=SIGMA):
        slopes = (priors or DEFAULT_PRIORS)["slopes"]
        self.sigma = sigma
        self.prior = {c: (slopes[c][0], slopes[c][1]) for c in COMPOUNDS}
        self.post = {c: Posterior(m, 1 / s**2) for c, (m, s) in self.prior.items()}

    def update_stint(self, compound, age, y):
        """Within-stint centred regression, so each stint's unknown base pace drops out."""
        a, y = np.asarray(age, float), np.asarray(y, float)
        if len(a) < 3:
            return
        sxx = ((a - a.mean()) ** 2).sum()
        if sxx == 0:
            return
        b = ((a - a.mean()) * (y - y.mean())).sum() / sxx
        p = self.post[compound]
        w = sxx / self.sigma**2
        prec = p.prec + w
        self.post[compound] = Posterior((p.mean * p.prec + b * w) / prec, prec, p.n_laps + len(a))

    def update_laps(self, df):
        for (_, _), g in df[df["clean"]].groupby(["Driver", "Stint"]):
            self.update_stint(g["Compound"].iloc[0], g["TyreLife"], g["fuel_corr"])

    def sample(self, compound, n, rng):
        p = self.post[compound]
        return np.clip(rng.normal(p.mean, p.sd, n), 0.002, None)
