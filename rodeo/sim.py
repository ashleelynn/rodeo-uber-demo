"""Simulative agents — surge-decay dynamics.

Division of labor with the forecaster:
  * The FORECASTING MODEL gives the surge BASELINE at each future minute — the
    level the market trends toward given time/weather/events (the slow signal).
  * The SIM models a TRANSIENT deviation from that baseline — a live spike that
    hasn't equilibrated yet (a venue just let out, rain hit, a train stalled).
    Riders balk at the high price (demand falls) and drivers reposition toward it
    (supply rises); both shrink the deviation. That feedback loop is what a pure
    forecaster can't express.

Linearizing the coupled mean-field ODEs

    dλ/dt = -α (s-1) λ + κ (λ_base - λ)
    dμ/dt =  β (s-1) μ - γ (μ - μ_base)

around the baseline gives, for the deviation d(t) = s(t) - s_base(t):

    d(t) = d0 * exp(-t / τ)          τ = decay time set by the elasticities

so a transient surge relaxes exponentially onto the forecast baseline. τ is the
one knob to calibrate against observed decay curves (train.calibrate_sim).
No transient (d0 = 0) => sim output == forecast baseline, exactly.
"""
import math

# decay time constant (minutes); derived from rider/driver elasticities.
# smaller tau = faster relaxation. Calibrate on telemetry; default ~ 10 min.
def tau_from_elasticities(alpha=0.9, beta=0.7, gamma=0.5, scale=6.0):
    return scale / (alpha + beta + gamma)


def simulate_decay(surge_now, baseline_series, dt_min=6, tau_min=None):
    """
    surge_now:        observed multiplier at t=0 (from the live rail; may spike
                      above the forecast baseline).
    baseline_series:  forecast baseline multiplier at each step (from surge model).
    returns:          simulated multiplier per step = baseline + decaying transient.
    """
    tau = tau_min if tau_min is not None else tau_from_elasticities()
    d0 = surge_now - baseline_series[0]          # transient deviation to relax
    out = []
    for i, _ in enumerate(baseline_series):
        t = i * dt_min
        deviation = d0 * math.exp(-t / tau)
        out.append(round(max(1.0, baseline_series[i] + deviation), 3))
    return out
