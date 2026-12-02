"""Live-quote anchoring — connects a real Uber quote to the model.

Flow (the demo):
  1. The Uber connector (claude.ai) returns a live fare estimate for the trip,
     e.g. UberX $58 for 873 Broadway -> Columbia at 4:30pm.
  2. implied_surge() backs out the multiplier Uber is applying right now:
         surge_now = live_price / modeled_base_fare(route)     (PRD R7.8)
  3. predict_trip(..., observed_surge_now=surge_now) anchors the forecast +
     decay sim to reality instead of to the historical prior.

The same function calibrates the base-fare model over time: at off-peak hours
(surge ~ 1.0), implied_surge should be ~1.0 — a persistent offset means the rate
card is stale (log it, tune RATE_CARDS).
"""
from . import fares


def implied_surge(live_price, dist_mi, dur_min, provider="uber"):
    """Back out the surge multiplier from a live quoted price."""
    base = fares.base_fare(provider, dist_mi, dur_min)
    if base <= 0:
        raise ValueError("base fare model returned <= 0")
    s = live_price / base
    # clamp to plausible surge range; outside it the base-fare model is off
    return round(min(max(s, 0.7), 5.0), 3)


def anchor_report(live_price, dist_mi, dur_min, provider="uber"):
    """Human-readable calibration line for the demo output."""
    base = fares.base_fare(provider, dist_mi, dur_min)
    s = implied_surge(live_price, dist_mi, dur_min, provider)
    return {
        "live_price": round(live_price, 2),
        "modeled_base_fare": base,
        "implied_surge": s,
        "note": ("no surge detected" if s <= 1.05 else
                 f"Uber is applying ~{s:.2f}x right now"),
    }
