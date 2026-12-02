# 🐎 Rodeo

**Google Flights for NYC rides — see every price, know when to book.**

Rodeo compares Uber, Lyft, and taxi prices for any NYC trip, then answers the question no ride-hail app will: **"book now, or wait?"** — backed by a machine-learned surge forecaster and an agent-based market simulation calibrated on 400,000+ real Uber trips.

> *"Surge is 2.1x right now — our simulation says it collapses to 1.2x in 14 minutes. Wait, and save $9. Or skip the surge entirely: a taxi is $19 flat."*

---

## The Problem

**NYC riders systematically overpay, and the platforms are built to keep it that way.**

- Prices for the *same trip* differ across Uber, Lyft, and taxis by **15–40%** — but comparing them means opening three apps and re-entering the trip every time.
- **Surge pricing is a black box.** Riders facing a 1.8x multiplier have no way to know whether it will collapse in 10 minutes (common after rain stops or a venue lets out) or keep climbing. So they either overpay or wait blindly.
- Taxis **don't surge** — fares are TLC-regulated — yet riders forget they exist because no mainstream app puts them in the comparison set.

Uber will never show you Lyft's price. Lyft will never tell you the surge is about to end. The information asymmetry is the business model — and it's worth billions a year in NYC alone, the densest ride-hail market in the US.

## The Solution

Rodeo is the independent layer on top of the ride-hail market: one request, every provider's price side by side, plus the **hero output** no one else has — a departure-time recommendation with a dollar amount attached:

```
t* = argmin over τ of  E[price(τ)] + V·E[wait(τ)]
```

Not a vague "prices may drop" badge. A verdict: **"Wait 12 min → save $7."**

Getting there takes two engines working together — and the second one is the differentiator.

### Engine 1 — Forecasting model (where surge is *headed*)

A LightGBM **quantile regression** model ([rodeo/surge_model.py](rodeo/surge_model.py)) trained via system identification on real NYC TLC trip records: we never need Uber's pricing formula, because we learn to *reproduce it* from its observable inputs. The label is what Uber actually charged (`actual fare ÷ modeled base fare`); the features are cyclically-encoded time, live weather, event let-outs, and subway disruptions. Quantile objectives (p10/p50/p90) mean every forecast ships with an honest confidence band, not just a point guess.

This gives the surge **baseline** — the level the market trends toward at each future minute.

### Engine 2 — Agent simulation (how fast surge *collapses*) ⭐

Forecasting predicts surge *onset*. The harder, more valuable question — the one the "wait 12 minutes" recommendation actually depends on — is how fast a live spike **relaxes**. That's a market-dynamics question, and we answer it by simulating the market ([rodeo/sim.py](rodeo/sim.py)).

When surge spikes, two populations of agents react and *push it back down*:

- **Riders balk** — demand drains as the price climbs.
- **Drivers reposition** — supply flows toward the surging zone.

We model this feedback loop as coupled mean-field ODEs — the continuous limit of an agent-based rider/driver simulation:

```
dλ/dt = −α·(s−1)·λ + κ·(λ_base − λ)     riders balk at high prices
dμ/dt =  β·(s−1)·μ − γ·(μ − μ_base)     drivers chase the surge
s     =  g(λ/μ)                          price re-clears each step
```

Linearized around the forecast baseline, a transient spike decays exponentially with a time constant **τ set by the behavioral elasticities (α, β, γ)** — calibrated by fitting simulated trajectories to *observed* surge-decay curves. The sim takes the live multiplier, decays the transient onto the forecaster's baseline, and hands the optimizer a minute-by-minute price trajectory.

**Why this matters:** a pure forecaster fundamentally cannot express "riders and drivers will react to this price and kill it" — that feedback loop is invisible to curve-fitting. We fit a behavioral simulation that reproduces real surge decay. That's the moat under the hero feature, and no incumbent has an incentive to build it — surge collapsing early is revenue they'd rather you not anticipate.

### Honest by construction

- Every prediction carries a quantile confidence band, displayed as *"likely to drop"* — never a guarantee.
- We validate against ground truth: predicted fares vs. what **Uber actually charged** for the same zone-pair and hour (TLC HVFHV records — see below).
- Taxis are always shown as the surge escape hatch: *"Or skip the surge — taxi is $X, fixed."*

---

## Try it — 60 seconds, zero install

The full pipeline (forecast → agent sim → recommendation) runs on a stdlib-only analytic bootstrap, no dependencies:

```bash
# 3 inputs: time, pickup, dropoff
python3 test_trip.py --time "2026-07-20 16:30" \
    --pickup "40.7359,-73.9911" --dropoff "40.8080,-73.9630" --offline

# the money shot: feed a live 2.2x spike and watch the agent sim
# relax it onto the forecast baseline, minute by minute
python3 test_trip.py --time "2026-07-20 16:30" \
    --pickup "40.7359,-73.9911" --dropoff "40.8080,-73.9630" --offline --surge-now 2.2
```

Drop `--offline` (and set `PREDICTHQ_TOKEN`) to pull live weather, events, and transit alerts. Use street addresses instead of coordinates to exercise the geocoder.

## Train on real Uber trips

DuckDB queries the NYC TLC parquet over HTTP — no bulk download:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-train.txt

# ~400k real Uber (HV0003) trips: label surge, join weather, train quantile models
python train.py --year 2024 --month 6 --sample 400000
# -> data/surge_lgbm_{p10,p50,p90}.txt   (auto-loaded by the CLI thereafter)
```

## Validate against what Uber actually charged

There is no public Uber price API — so our ground truth is Uber's *real charged fares* from TLC records:

```bash
python test_trip.py --time "2024-06-18 16:30" \
    --pickup "40.7359,-73.9911" --dropoff "40.8080,-73.9630" \
    --compare --year 2024 --month 6
```

Prints predicted vs. actual Uber median and p25–p75 for that zone-pair + hour-of-week, and whether the prediction lands inside the real interquartile range.

---

## Why now, and why this wins

- **Comparison apps died on revoked API keys** (Obi/Bellhop). The sanctioned partnership rails — Lyft Concierge, Uber Guest Rides, Curb Flow — now contractually permit quoting and booking on a rider's behalf. Building on the rails, not scraping, is the durable path (full integration strategy in [Rodeo-PRD.md](Rodeo-PRD.md)).
- **NYC publishes the training data.** TLC's High Volume For-Hire Vehicle records — every Uber/Lyft trip with zones, fares, timestamps — let us bootstrap the surge model *before* collecting a single quote of our own telemetry.
- **The moat compounds.** Every quote Rodeo serves is logged; that telemetry retrains the forecaster and recalibrates the sim's elasticities. The prediction gets better with usage in a way no rate-card estimator can match.
- **North star:** verified rider dollars saved — from picking the cheaper provider *and* from acted-on "wait" recommendations.

## Under the hood

| Source | Use | Auth |
|---|---|---|
| NYC TLC HVFHV parquet | training labels + ground-truth validation | none |
| Open-Meteo (forecast + archive) | precipitation / temperature features | none |
| PredictHQ | event let-out proximity | `PREDICTHQ_TOKEN` env |
| MTA GTFS-RT alerts | subway-disruption feature | none |
| Nominatim / OSM | address geocoding | none |

```
rodeo/
  config.py       endpoints, provider codes, NYC rate cards
  zones.py        TLC zone centroids + nearest-zone + haversine
  fares.py        rate-card base fare, surged price, taxi meter
  features.py     cyclical encoding + hour-of-week prior + feature vector
  surge_model.py  AnalyticSurgeModel (bootstrap) | LightGBMSurgeModel (trained)
  sim.py          agent-based surge-decay simulation (mean-field ODEs)
  sources.py      live connectors (weather/events/transit/geocode)
  predict.py      orchestration: 3 inputs -> quote + forecast + recommendation
  compare.py      predicted vs. actual TLC Uber fares
train.py          TLC + weather -> LightGBM quantile models
test_trip.py      CLI
```

**Status:** end-to-end pipeline, forecaster, agent sim, and departure-time optimizer are runnable today. Next: learned zone-hour priors from TLC, live routing, and rail integrations per the [PRD](Rodeo-PRD.md).

---

# Appendix: hackathon MVP web app (app.py + scripts/)

NYC ride-comparison web app combining a live-location route map, scraping-first current estimates, SQLite telemetry, and a real-data LightGBM surge model trained from NYC TLC High Volume For-Hire Vehicle trips.

## Run the connected demo

On macOS, install the two model runtime dependencies once:

```bash
brew install uv libomp
```

```bash
npm install
npm run demo
```

Open <http://localhost:3000> and allow location access when prompted. The Node API serves the product and proxies forecasts to the local Python model service. The map uses browser geolocation, OpenStreetMap tiles, and OSRM routing without a paid map key.

For backend-only work, use `npm start`. For the prediction service alone, use `npm run start:predict`.

## Prediction model

The included quantile LightGBM models use real NYC TLC HVFHV trip records from January 2024. The inferred surge label compares each provider and pickup zone's fare per mile against its weekday off-peak baseline. The current held-out results are approximately 0.16 p50 MAE and 75% empirical coverage for the nominal 80% interval.

To rebuild the training artifacts:

```bash
uv run python3 scripts/fetch_data.py
uv run python3 scripts/train_model.py
```

This is historical inferred prediction data, not live bookable Uber or Lyft inventory. Current public estimates and all unavailable-source fallbacks remain explicitly labeled in the UI.

## Verify

```bash
npm run check
```

See `TECHNICAL_SPEC_V2.md` for source-quality and fallback rules.
