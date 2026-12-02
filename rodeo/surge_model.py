"""Surge model — predicts the multiplier (with a confidence band) from features.

Two interchangeable backends behind one interface:
  * LightGBMSurgeModel  -- the real model, trained on TLC data (train.py). Quantile
                           regression at alpha=0.1/0.5/0.9 gives the 80% band.
  * AnalyticSurgeModel  -- numpy-only bootstrap so predict/CLI work before training.

predict() returns dict: {p10, p50, p90}  (multipliers, floored at 1.0).
"""
import json
import os
from . import config
from .features import FEATURE_NAMES, to_vector


class AnalyticSurgeModel:
    """Feature-driven closed form. Mirrors the math spec: a base surge (from the
    zone-hour prior) plus additive bumps for weather / events / transit, then a
    quantile spread. Not trained — a calibrated stand-in for LightGBM."""
    name = "analytic-bootstrap"

    def predict(self, feat):
        s = feat["zone_hour_prior"]                       # learned/prior base
        s += 0.45 * min(feat["precip_mm"], 3.0) / 3.0     # rain now  (up to +0.45)
        s += 0.35 * min(feat["precip_next30_mm"], 3.0) / 3.0
        s += 0.50 * feat["event_proximity"]               # venue let-out (0..1)
        s += 0.30 * feat["transit_alert"]                 # subway disruption (0..1)
        s += 0.10 * (feat["trailing_surge"] - 1.0)        # momentum
        s = max(1.0, s)
        # heteroscedastic band: more uncertainty when surge is high
        spread = 0.05 + 0.06 * (s - 1.0)
        return {"p10": round(max(1.0, s - spread), 3),
                "p50": round(s, 3),
                "p90": round(s + spread, 3)}


class LightGBMSurgeModel:
    """Loads three boosters (one per quantile) saved by train.py."""
    name = "lightgbm"

    def __init__(self, path=config.MODEL_PATH):
        import lightgbm as lgb
        base = path.rsplit(".", 1)[0]
        self.models = {q: lgb.Booster(model_file=f"{base}_{q}.txt")
                       for q in ("p10", "p50", "p90")}

    def predict(self, feat):
        x = [to_vector(feat)]
        out = {q: float(m.predict(x)[0]) for q, m in self.models.items()}
        # enforce monotone quantiles + floor at 1.0
        p10, p50, p90 = sorted(max(1.0, out[k]) for k in ("p10", "p50", "p90"))
        return {"p10": round(p10, 3), "p50": round(p50, 3), "p90": round(p90, 3)}


def load_model():
    """Prefer the trained LightGBM model; fall back to analytic bootstrap."""
    base = config.MODEL_PATH.rsplit(".", 1)[0]
    if os.path.exists(f"{base}_p50.txt"):
        try:
            return LightGBMSurgeModel()
        except Exception as e:
            print(f"[surge_model] LightGBM load failed ({e}); using analytic.")
    return AnalyticSurgeModel()
