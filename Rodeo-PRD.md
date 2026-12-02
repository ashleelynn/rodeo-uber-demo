# Rodeo — Product Requirements Document

**Version:** 0.2 (Draft) · **Author:** Lynsey · **Last updated:** July 18, 2026 · **Status:** In review
**Market:** New York City (5 boroughs + EWR/JFK/LGA)

> **Changelog v0.1 → v0.2**
> - **Integration path committed.** Uber and Lyft pricing + booking now run primarily on the partnership API rails — **Lyft Concierge** and **Uber Guest Rides / Uber for Business** — rather than modeled estimates. Modeled estimates are demoted to a graceful-degradation fallback (§7, §12).
> - **Surge Prediction Engine deepened** (§8) with an explicit modeling spec: point-process demand model, cyclical time encoding, LightGBM with quantile confidence bands, and an agent-based / mean-field surge-decay simulator.
> - **"Book now or wait" upgraded to a departure-time optimization** (§6.5) — the hero output is a single recommendation ("wait 12 min, save $7"), not just a directional badge.
> - **Scheduled rides** moved from hard non-goal to a deferred, partner-rail-enabled stretch (§3, §6.5).
> - Open dependency added: comparison-display permission on the Concierge / Guest Rides contracts (§7.2, §14).

---

## 1. Overview

Rodeo is a ride-hailing app for NYC that lets riders compare live prices and ETAs across **Uber, Lyft, and Curb** (licensed yellow/green taxis) in a single request flow, see recent surge history for each route, and receive predictions about when surge pricing will rise or fall — so riders can decide whether to **book now, wait, or switch providers**.

Live Uber and Lyft prices and bookings are sourced through partnership API rails — **Lyft Concierge** and **Uber Guest Rides / Uber for Business** — which are contractually sanctioned to quote and dispatch rides on a rider's behalf. Curb runs on **Curb Flow**. This replaces the previous plan of leading with modeled estimates; modeling now backs prediction and graceful degradation, not the primary price feed.

The booking experience mirrors the standard ride-hail flow riders already know (set pickup, set destination, pick a tier, book, track), with the comparison and surge-intelligence layer added on top.

**One-line pitch:** *"Google Flights for NYC rides: see every price, know when to book."*

---

## 2. Problem Statement

NYC riders routinely overpay because prices for the same trip differ across Uber, Lyft, and taxis by 15–40%, and checking requires opening 2–3 apps and re-entering the trip.

Surge pricing is opaque. Riders don't know if a 1.6x surge will collapse in 10 minutes (common after rain stops or a venue lets out) or climb further. They either overpay or wait blindly.

Taxis (Curb) don't surge — metered/upfront fares are TLC-regulated — but riders systematically forget taxis exist as an option because they aren't in the comparison set of any mainstream app.

**Why now**
- Curb has opened up: Curb Flow is an open API aggregating ride demand across platforms, and it just expanded its Lyft integration to NYC (July 2026), signaling Curb actively wants third-party demand partners.
- The partnership rails that power book-on-behalf-of-a-rider products — **Lyft Concierge** and **Uber Guest Rides / Uber for Business** — are live and contractually permit quoting and dispatching rides for a third party. These are the durable rails the last generation of comparison apps never secured (Obi/Bellhop died on revocable consumer-API keys). Building on the sanctioned rails is the moat.
- NYC is the densest, highest-frequency ride-hail market in the US, with uniquely rich public data (TLC trip records) to bootstrap surge modeling.

---

## 3. Goals & Non-Goals

### Goals (v1)

| # | Goal | Success signal |
|---|---|---|
| G1 | Rider sees side-by-side prices for Uber, Lyft, and Curb for any NYC trip in < 3 seconds | p95 quote latency < 3s |
| G2 | Rider can complete a booking on their chosen provider without re-entering trip details | ≥ 90% of handoffs carry pickup + dropoff through |
| G3 | Rider sees surge state now + trailing surge history for that route/zone | Surge card shown on 100% of surge-eligible quotes |
| G4 | Rider gets an actionable "book now vs. wait" recommendation with a confidence level | Direction accuracy ≥ 70% at 15-min horizon (§8) |
| G5 | Ship legally durable data integrations — partnership API rails (Lyft Concierge, Uber Guest Rides), not scraping and not unlicensed API use | ≥ 90% of Uber/Lyft quote volume on contractual rails at GA |

### Non-Goals (v1)
- Markets outside NYC.
- Providers beyond Uber, Lyft, Curb (no Via, Revel, Juno-style additions yet).
- Multi-stop optimization, ride pooling comparison.
- Driver-side product of any kind.
- Being the merchant of record for Uber/Lyft rides (we book via the provider rails or hand off; we do not process ride payments for third parties in v1 unless a partnership grants it).

**Deferred (not v1, but on the roadmap):** **Scheduled / book-ahead rides.** Both Lyft Concierge and Uber Guest Rides support future-dated ride requests, so scheduling becomes technically cheap once the rails are live. It is intentionally out of v1 scope to keep the launch surface tight, but the surge-prediction engine makes "schedule your airport run for the cheapest departure window" a natural fast-follow (see §6.5, R5.7).

---

## 4. Target Users & Personas

- **The Frequent Optimizer** — commutes or travels by ride-hail 5+ times/week (e.g., outer-borough → Manhattan, airport runs). Price sensitive, high LTV, will change behavior for $4–8 savings per trip.
- **The Event-Nighter** — leaves concerts, games, bars at peak surge. The surge prediction feature is built for this persona: *"surge is 2.1x, predicted to drop below 1.3x in ~18 min — a taxi via Curb is $19 flat right now."*
- **The Tourist/Visitor** — doesn't know NYC taxi pricing is competitive; comparison surfaces taxis as a legitimate, often cheaper option.

---

## 5. Competitive Landscape

| Product | Status | Lesson for Rodeo |
|---|---|---|
| Obi (formerly Bellhop) | Shut down | Proved demand for comparison; died when platform API access was revoked. Data strategy must run on contractual rails, not a single revocable key. |
| RideGuru | Alive, estimate-only | Static rate-card estimates, no live surge, no booking. Table stakes, not a product. |
| Google Maps ride tab | Removed | Uber/Lyft pulled integrations. Confirms platforms resist being commoditized — expect the same pressure. |
| Lyft app (Curb integration) | Live in NYC | Lyft now shows taxis inside Lyft — validation that cross-network supply is where the market is going, and that Curb partners readily. |

**Positioning:** Rodeo is the only place all three networks appear side by side with surge intelligence. Neither Uber nor Lyft will ever show each other's prices.

---

## 6. Core Product Requirements

### 6.1 Trip setup (parity with Uber UX)
- **R1.1** Map-first home screen with current-location pickup default, search-driven destination entry (autocomplete via Google Places or Mapbox, biased to NYC).
- **R1.2** Saved places (Home, Work, custom), recent destinations.
- **R1.3** Pin-drop adjustment for pickup with the standard "meet at" snapping behavior.
- **R1.4** Support address, POI, and airport terminal-level pickup/dropoff.

### 6.2 Comparison screen (the core surface)
- **R2.1** After destination entry, show a unified quote sheet with one row per provider-tier:
  - Uber (via Guest Rides): UberX, Comfort, Black, XL (tiers subject to what the rail returns)
  - Lyft (via Concierge): Standard, Extra Comfort, Black, XL
  - Curb: Taxi (metered estimate and/or upfront price where available)
- **R2.2** Each row shows: price (or estimate range), pickup ETA, surge badge if multiplier > 1.0, and a savings delta vs. the most expensive comparable tier ("$11 cheaper").
- **R2.3** Default sort: comparable-tier price ascending. Secondary sorts: fastest pickup, total trip time.
- **R2.4** Quotes carry a freshness timestamp and auto-refresh every 30–60s while the sheet is open; stale quotes (> 90s) are visually flagged and re-fetched before booking.
- **R2.5** Estimate-quality labeling is mandatory and honest: each price is tagged **LIVE** (rail-sourced quote from Concierge / Guest Rides / Curb Flow), **UPFRONT** (bookable price), or **MODELED** (Rodeo estimate from rate cards + surge model, used only on rail degradation). Never present a modeled number as a bookable price.
- **R2.6** Curb rows never show surge UI; instead show *"Fixed metered pricing — no surge"* as a persistent educational element, since this is Curb's structural advantage and a core reason it's in the comparison set.

### 6.3 Booking & handoff
- **R3.1 (Primary path — rail booking):** Book natively in Rodeo on the provider rail. Rider confirms in Rodeo; the ride is dispatched via the provider's booking API — **Curb Flow** for taxis, **Lyft Concierge** for Lyft, **Uber Guest Rides** for Uber — and tracking surfaces in Rodeo where the rail exposes it.
- **R3.2 (Fallback path — deep-link handoff):** If a rail is unavailable, degraded, or a specific tier isn't bookable via the rail, tapping a row deep-links into the provider's app with pickup and dropoff pre-filled. Rodeo re-verifies the deep link renders the same trip; nightly automated checks detect provider deep-link changes.
- **R3.3** Post-booking/handoff, Rodeo asks (once, dismissible) *"What price did you get?"* to close the loop on quote accuracy; optionally, riders can enable receipt parsing (email-forwarding or account linking) to automate this.
- **R3.4** On the deep-link fallback path, ride tracking, safety features, payment, cancellation, and support are the responsibility of the booking provider; Rodeo must set this expectation clearly in UI. On the rail path, Rodeo surfaces provider-supplied status.

### 6.4 Surge history ("Recent surges")
- **R4.1** For the current pickup zone (NYC TLC taxi-zone granularity, 263 zones), show a 24-hour sparkline of observed surge multiplier for Uber and Lyft, sampled from Rodeo's own quote telemetry (§7.4).
- **R4.2** Show a 7-day "typical surge by hour" heatmap for the route's pickup zone (e.g., *"Fri 11pm–1am usually 1.5–2.2x here"*).
- **R4.3** Annotate known surge drivers when detected: precipitation start/stop, major events (venue calendars: MSG, Barclays, stadiums, Broadway curtain times), subway service alerts (MTA GTFS-RT).
- **R4.4** Curb is explicitly excluded from all surge UI (no surge exists); the surge section compares Uber vs. Lyft only, with Curb shown as the flat-price baseline.

### 6.5 Surge prediction ("Book now or wait") — the hero output
- **R5.1** For every surge-active quote, produce a directional forecast — **RISING, FALLING, or STABLE** over the next 15 and 30 minutes — with a confidence band (High/Med/Low) and an expected multiplier range (§8).
- **R5.2 (Departure-time optimization — the recommendation).** The forecast is not the deliverable; the **recommendation** is. Over the departure window `[now, now + 60 min]`, Rodeo computes:

  ```
  t* = argmin over τ of  E[ price(τ) ]  +  V · E[ wait(τ) ]
  ```

  where `price(τ)` is the forecast fare trajectory and `V` is a rider value-of-time parameter (default from a simple $/min prior, overridable in settings). The UI leads with one bold verdict — *"Wait 12 min → save $7 (Lyft drops to 1.2x)"* or *"Book now — it only goes up from here"* — with the per-provider cards underneath.
- **R5.3** When the recommendation is to wait, offer a **"Watch this trip"** price-drop notification (push when the quoted price for the saved trip falls below a rider-set or auto-suggested threshold).
- **R5.4** Always show the **Curb escape hatch** alongside predictions: *"Or skip the surge — taxi is $X."*
- **R5.5** Predictions must display honestly as probabilistic (*"likely to drop"*) — never as guarantees. Copy review required; this is a trust-critical surface.
- **R5.6** All predictions and outcomes are logged for offline accuracy measurement (§8, §10).
- **R5.7 (Deferred / stretch — schedule ahead).** For recurring or planned trips (esp. airport runs), let riders schedule the ride for the optimizer's recommended cheapest departure window, dispatched via the Concierge / Guest Rides future-ride endpoints. Out of v1 scope; noted here because R5.2's optimizer already computes the needed signal.

### 6.6 Accounts, payments, misc.
- **R6.1** Account: email/Apple/Google sign-in. Anonymous browsing of quotes allowed; booking and watch-notifications require an account.
- **R6.2** Payments in v1 exist where Rodeo books on a rail (Curb, and Concierge/Guest Rides where the contract routes payment through Rodeo): Stripe with Apple Pay/Google Pay. Where the rail bills the rider directly or booking is a deep-link handoff, no stored payment is needed.
- **R6.3** Notifications: price-drop watches (R5.3), surge-ending alerts, booking status (rail bookings).
- **R6.4** Accessibility: VoiceOver/TalkBack support on the quote sheet; surge color badges must also encode state in text/shape.

---

## 7. Data & Integration Strategy (the hard part)

This section is the plan of record for "actually works." The blunt reality as of July 2026:

- **Uber:** The public consumer/developer rides API is restricted, and Uber's API Terms prohibit using the general **Price Estimates** endpoint for comparison against competing services. The sanctioned path is the **Uber Guest Rides / Uber for Business** rail — the contract that powers concierge-style third-party booking — under which quoting and dispatching on a rider's behalf is permitted. **Rodeo builds on this rail, not the consumer API.**
- **Lyft:** The legacy public developer API is discontinued for new applications; the sanctioned path is **Lyft Concierge** (Lyft Business), which exposes cost-estimate and ride-request endpoints for booking on behalf of a third party. **Rodeo builds on Concierge.**
- **Curb:** **Curb Flow** is an open API built to aggregate third-party ride demand into the taxi network, with named partners including Uber and Lyft (Lyft's NYC integration launched July 2026). Curb is the most partnership-ready and is our first signed integration and native booking rail.

### 7.1 Integration tracks per provider

| Provider | Track A — primary (committed) | Track B — degradation fallback |
|---|---|---|
| **Curb** | **Curb Flow** partnership: live taxi availability, upfront pricing, native booking + dispatch through Rodeo. BD priority #1. | Modeled taxi fare from TLC rate card (metered formula) + routing distance/time. Deep-link to Curb app for booking. |
| **Uber** | **Uber Guest Rides / Uber for Business** rail: contractual fare quotes + booking on the rider's behalf. BD priority #2; onboarding may be gated on entity/volume. | (1) Modeled rate-card + live-surge-inference estimate, labeled **MODELED**; (2) deep-link handoff for booking. Used only when the rail is down or a tier isn't rail-quotable. |
| **Lyft** | **Lyft Concierge** rail: cost-estimate + ride-request endpoints for booking on the rider's behalf. BD priority #2 (tied). | Same fallback pattern as Uber: modeled estimate + deep-link booking. |

**Track A is now the committed launch path for pricing and booking, not aspirational BD.** Modeled estimates exist to keep a column of the quote sheet alive if a rail degrades — they are the safety net, not the plan.

### 7.2 Legal & contractual guardrails (requirements, not suggestions)
- **R7.1** Uber/Lyft pricing and booking run **only** on the sanctioned rails (Guest Rides, Concierge) or a deep-link handoff — never the restricted consumer APIs, and never scraping.
- **R7.2 (Comparison-display permission — open dependency).** Concierge and Guest Rides are built for **booking on behalf of a rider**; whether the contract permits **displaying the quote side-by-side against a competing provider** is a per-rail ToS/contract question that BD + counsel must confirm in writing before GA. If a rail permits booking but not comparative display, that provider's live number may need to render only on its own card / at booking time, with the comparison built from Curb + modeled context. **This is the single most important thing to nail down in the first BD/legal review.**
- **R7.3** No credentialed scraping of provider apps/sites by Rodeo-operated accounts at scale.
- **R7.4** All modeled estimates are labeled and never presented as provider-guaranteed prices (ties to R2.5).
- **R7.5** Trademark use: provider names/logos used nominatively only; no implication of endorsement. *"Rodeo is not affiliated with Uber, Lyft, or Curb"* footer until partnerships say otherwise.
- **R7.6** Each rail integration ships with a **kill switch, rate limiter, and estimate-quality label**, so a revoked or throttled rail degrades one column of the quote sheet, never the app.

### 7.3 Supporting data sources (all licensed/public)
- **NYC TLC:** taxi rate card (fare math), 263 taxi zones (surge/geo indexing), historical HVFHV trip records (Uber/Lyft trips with pickup/drop zones, fares, and driver pay — published with lag; the backbone of surge-pattern training data).
- **Weather:** NWS/NOAA API (precipitation nowcasts are the single strongest exogenous surge predictor).
- **Events:** venue calendars (Ticketmaster/SeatGeek APIs; MSG/Barclays/Yankee Stadium/Citi Field/Broadway schedules).
- **Transit disruptions:** MTA GTFS-RT service alerts (subway outages push ride-hail demand).
- **Maps/geocoding/routing:** Google Maps Platform or Mapbox (build vs. cost decision in eng design).

### 7.4 Rodeo's own telemetry (the moat)
- **R7.7** Every quote Rodeo obtains (any rail) is logged: timestamp, provider, tier, pickup/drop zone, price, ETA, inferred surge multiplier. This corpus powers surge history (R4) and prediction (R5) and compounds into the defensible asset.
- **R7.8** Surge multiplier inference: where a rail doesn't expose the multiplier directly, infer it as `(observed price) ÷ (modeled base fare for that route/tier)`. Validate the base-fare model against off-peak observations weekly.
- **R7.9** Crowdsourced verification loop (R3.3 receipts) feeds quote-accuracy calibration per provider/zone/hour.
- **R7.10** Privacy: telemetry is keyed by zone + time, not rider identity, for modeling. Rider-linked trip data used only for that rider's features. Publish a plain-English privacy policy; comply with NY SHIELD Act; no sale of trip data.

### 7.5 Explicit launch gate
- **R7.11** GA launch requires, at minimum: **Curb live (Track A or B)**; **at least one of Uber/Lyft live on its Track A rail** with comparison-display permission confirmed (R7.2); the other provider live on Track A **or** its labeled fallback; and surge prediction meeting the §8 accuracy gate or shipping in history-only mode. Partnership breadth is upside; the comparison-display legal clearance is a hard blocker.

---

## 8. Surge Prediction Engine (feature spec)

### 8.1 Problem framing
Per **(pickup zone, provider, tier)**, predict the surge multiplier `s` at `t+15m` and `t+30m`, plus a direction class {RISING, FALLING, STABLE}, and feed R5.2's departure-time optimizer. Taxi (Curb) is excluded — no surge by regulation; Curb rows are the fixed-price baseline in UI.

The core insight: **surge is a supply/demand imbalance**, and we never need Uber's or Lyft's exact formula. We model the two drivers of price and treat the pricing engine as a black box we learn to reproduce (system identification). Everything below is trainable on TLC HVFHV history plus Rodeo's own quote telemetry.

### 8.2 Layered model

**Layer 1 — Demand as a point process.** Ride requests per zone per time-bin are overdispersed count data, so model them as Negative Binomial (Poisson with a dispersion term):

```
N_{z,t} ~ NegBinom(mean = λ_{z,t}, dispersion = r)
log λ_{z,t} = f(features)
```

Time is **cyclically encoded** (never raw hour): `hour_sin/cos = sin/cos(2π·hour/24)`, same for day-of-week — so 11pm and midnight are adjacent.

**Layer 2 — Supply proxy.** Available drivers are not directly observed; proxy from pickup ETA (`ρ ≈ (c / wait)²` from spatial-queueing intuition — denser supply ⇒ shorter waits) and from the censoring signal in TLC completed-trip counts.

**Layer 3 — Surge map (system ID).** Fit the observed multiplier to the demand/supply ratio as a smoothed, capped, monotonic curve, e.g. `s = 1 + a·softplus(b·(ratio − 1))`, clipped to `[1, s_max]`. Fit both the interpretable parametric form and a gradient-boosted model directly on features, and compare.

**Layer 4 — Surge decay simulation (the differentiator).** Forecasting predicts surge *onset*; the harder, more valuable question is how fast it *relaxes*. Model the feedback loop as calibrated mean-field ODEs (the continuous limit of an agent-based rider/driver sim):

```
dλ/dt = base_demand − α·(s−1)·λ            # riders balk as price climbs
dμ/dt = β·(s−1)·μ_neighbors − γ·μ          # drivers reposition toward surge
s      = g(λ/μ)                             # price re-clears each step
```

Calibrate the elasticities `α, β, γ` by fitting simulated trajectories to observed surge-decay curves in our telemetry. "We fit a behavioral simulation that reproduces real surge decay" is the standout result — but it only ships if it **beats** the simpler baselines below (§8.4).

### 8.3 Features
- Trailing multiplier series for the zone (own telemetry, 1–5 min resolution)
- Cyclical time features: hour, day-of-week, holiday, "bar close" / "curtain time" proximity flags
- Weather: precipitation now + 30-min nowcast, temperature extremes
- Events: venue event end-time proximity within zone buffer
- Transit: active MTA alerts affecting lines serving the zone
- Neighbor-zone surge (spatial spillover — surge propagates between adjacent zones)
- Historical priors from TLC HVFHV records (long-run zone/hour fare patterns)

### 8.4 Modeling plan (phased)
- **Phase 0 (launch):** heuristic + historical prior ("typical surge by hour" tables from TLC data and early telemetry). Ships the heatmap (R4.2) and a low-confidence directional signal.
- **Phase 1:** **LightGBM per horizon** on own telemetry once ≥ 4–6 weeks of dense polling exists — trained with a Poisson/Tweedie objective for demand and, critically, **quantile objectives (`alpha = 0.1 / 0.5 / 0.9`) to emit the confidence band directly** (median + 80% interval → R5.1's expected multiplier range). Likely sufficient for a long time; resist jumping to deep learning.
- **Phase 2 (only if metrics stall):** the surge-decay simulator (§8.2 Layer 4) and/or a temporal-graph model over the 263-zone adjacency. Ship only if it beats the Phase-1 baseline on held-out decay curves.

### 8.5 Accuracy targets & honesty rules
- Direction accuracy **≥ 70% @ 15 min, ≥ 60% @ 30 min** before predictions earn High/Med confidence labels; below threshold, the feature ships in **history-only mode** (no forecasts) — degrade gracefully rather than guess.
- Report the operationally honest metric too: **precision/recall on "will it surge > 1.25x?"** — that's the actual decision the rider makes.
- Backtest the R5.2 recommender on TLC/telemetry history: for real trips, did leaving at `t*` beat leaving-now on realized price? Report **average $ saved and % of trips improved** (this is also the north-star input, §10).
- Confidence-label mapping is set by measured calibration, reviewed weekly.
- A public-facing "how good are our predictions" stat is a candidate trust feature post-launch.

---

## 9. System Architecture (v1 sketch)

**Clients:** iOS first (Swift/SwiftUI), Android fast-follow (by GA + 1 quarter). NYC skews iOS but not overwhelmingly.

**Backend:** API gateway + services (candidate: TypeScript/Node or Go) —
- **quote-service:** fans out to provider adapters (`curb-flow`, `uber-guest-rides`, `lyft-concierge`, `taxi-fare-model`), normalizes to a common Quote schema, enforces freshness.
- **surge-service:** telemetry ingestion, zone-level surge state, history queries.
- **prediction-service:** model serving (Phase 0 tables → Phase 1 LightGBM endpoints → optional Phase 2 simulator) and the R5.2 departure-time optimizer.
- **booking-service:** rail booking (Curb Flow, Concierge, Guest Rides), deep-link construction + nightly link-integrity checks.
- **watch-service:** saved-trip price watches, push notifications.

**Data:** Postgres (+PostGIS for zones) for OLTP; object storage + warehouse (Snowflake — existing team familiarity) for telemetry/model training; Redis for hot surge state.

**Provider adapters are isolation boundaries:** each has its own kill switch, rate limiter, and estimate-quality label, so a revoked rail degrades one column of the quote sheet, never the app.

**Quote schema (normalized):**
```
{ provider, tier, price_low, price_high, currency,
  quality: LIVE | UPFRONT | MODELED,
  surge_multiplier?, eta_pickup_s, expires_at,
  booking: { type: RAIL | DEEPLINK, payload } }
```

---

## 10. Success Metrics

| Category | Metric | v1 target (90 days post-GA) |
|---|---|---|
| Activation | Search → quote sheet viewed | ≥ 85% of sessions with destination set |
| Core value | Quote sheets where cheapest option ≠ Uber | Track; hypothesis ≥ 40% |
| Conversion | Quote sheet → booking action (rail or handoff) | ≥ 25% |
| Accuracy | Median quote error vs. verified receipts (fallback/modeled rows) | ≤ 8% per provider |
| Prediction | 15-min direction accuracy | ≥ 70% |
| Recommendation | % of "wait" recommendations that realized ≥ predicted savings | Track; hypothesis ≥ 60% |
| Retention | 4-week retention of riders with ≥ 2 trips in week 1 | ≥ 35% |
| Trust | "Price I got matched what Rodeo showed" (in-app survey) | ≥ 80% agree |
| Durability | % of Uber/Lyft quote volume on contractual rails | Rising QoQ; ≥ 90% at GA |

**North-star candidate:** verified rider savings per month (sum of price deltas between chosen and most-expensive comparable option on completed trips, plus savings realized from acted-on "wait" recommendations).

---

## 11. Monetization (directional, not v1-blocking)
- Booking/referral fees where rails permit (Curb native bookings first; Concierge/Guest Rides per contract).
- **Rodeo Pro** subscription: unlimited price watches, longer surge history, airport-run scheduling & alerts (ties to R5.7).
- Aggregated, anonymized NYC mobility-pricing insights (data product) — only under the privacy commitments in R7.10.
- **Explicitly out:** selling rider data; pay-to-rank placement in the quote sheet (ranking integrity is the product).

---

## 12. Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| **A rail contract permits booking but *not* comparison display** (R7.2) | Medium | High | Confirm in first BD/legal review; fallback UI renders the rail's live price on its own card / at booking, builds comparison from Curb + modeled context; Curb-anchored value prop survives |
| Uber/Lyft decline the Guest Rides / Concierge rails or gate on volume | Medium–High | High | Adapter isolation + kill switches; labeled modeled-estimate fallback keeps the column alive; Curb-anchored value prop and telemetry moat grow regardless |
| Modeled fallback estimates diverge from real prices → trust erosion | Medium | High | Rails are primary (LIVE), so modeled numbers are the exception; receipt verification loop, per-zone calibration, honest MODELED labeling, §8 accuracy gate |
| Deep links change/break silently | Medium | Medium | Nightly automated link-integrity checks, fast-patch process |
| Legal pressure (C&D) over data methods | Low–Medium | High | Building on sanctioned rails (R7.1) sharply lowers this vs. scraping; counsel-reviewed comparison-display clearance (R7.2); per-rail kill switch |
| Surge prediction underperforms → feature reads as gimmick | Medium | Medium | Graceful degradation to history-only mode; ship prediction/recommendation only above the §8 accuracy gate |
| Curb partnership stalls | Low | High | TLC rate-card fare math + Curb deep link is a fully shippable fallback |
| Congestion pricing / TLC rule changes shift fare math | Medium | Low | Rate-card config is data, not code; monitor TLC rulemaking |

---

## 13. Milestones

| Phase | Scope | Exit criteria |
|---|---|---|
| **M0 — Foundations (wks 1–4)** | Quote schema, taxi fare model, maps/geocoding, telemetry pipeline; **Curb + Concierge + Guest Rides BD/legal outreach initiated (incl. comparison-display question)** | Modeled 3-provider quote sheet working internally for any NYC trip |
| **M1 — Alpha (wks 5–10)** | iOS app: trip setup, quote sheet, deep-link handoff, surge history heatmap (Phase 0), receipt feedback prompt; **first rail integrated in sandbox (Curb or whichever of Concierge/Guest Rides lands first)** | 50-user friends-and-family alpha; estimate error baseline measured |
| **M2 — Beta (wks 11–18)** | Rail bookings live (Curb + ≥1 of Uber/Lyft); price watches; departure-time recommender (R5.2); surge prediction Phase 0→1 if telemetry sufficient | 1,000-rider NYC beta; §10 metrics instrumented; comparison-display permission confirmed |
| **M3 — GA (wks 19–24)** | Launch gate R7.11 met; App Store launch; Android build started | Public NYC launch |

---

## 14. Open Questions
1. **Comparison-display permission (highest priority):** do the **Lyft Concierge** and **Uber Guest Rides** contracts permit showing their quote side-by-side against a competitor, or only booking on the rider's behalf? This gates the core surface (R7.2).
2. **Concierge / Guest Rides eligibility:** minimum volume/entity requirements? Is a pre-launch startup eligible, or is this a post-traction conversation? What are the fare-quote rate limits (drives R2.4 refresh cadence and telemetry density)?
3. **Curb Flow scope:** does it expose rider-facing quote/booking endpoints to demand partners of Rodeo's size, or is it fleet-supply oriented?
4. **Scheduling (R5.7):** do Concierge/Guest Rides future-ride endpoints support the schedule-ahead flow we'd want, and does pricing lock at schedule time or dispatch time?
5. **Payment routing:** on the rails, does the rider pay the provider directly or does billing route through Rodeo (drives R6.2 and merchant-of-record posture)?
6. **Maps provider:** Google (better NYC POI/autocomplete) vs. Mapbox (cost, flexibility)?
7. **Congestion Relief Zone tolling and per-trip surcharges:** confirm current TLC surcharge table for the fare model (changes periodically).
8. **TLC licensure:** do we need any NYC regulatory registration to dispatch taxis natively via Curb Flow, or does Curb's licensure cover demand partners?
9. **Brand/legal check on the name "Rodeo"** (existing marks in transportation?).

---

## Appendix A — Curb fare model (v0 spec)
Metered NYC yellow taxi estimate = flag drop + (per-mile rate × miles) + (per-minute rate × minutes in slow traffic) + fixed surcharges (MTA state surcharge, improvement surcharge, congestion surcharges, nighttime/peak surcharges where applicable, airport fees for JFK/LGA/EWR trips) + tolls. Rates sourced from the current TLC rate card as config; route distance/time from the routing provider using time-of-day traffic. Output a range (±10%) until receipt-verified calibration tightens it. Where Curb offers upfront pricing (available in NYC), prefer the upfront number and label **UPFRONT**.

## Appendix B — Deep link requirements (fallback path)
- **Uber:** universal link with client id, pickup/drop lat-lng + nickname/address params.
- **Lyft:** `lyft://` / universal link with ride type + pickup/drop lat-lng.
- **Curb:** app deep link with destination prefill where supported; fallback to app open.
- All links verified nightly by automated device tests; breakage pages the on-call.

## Appendix C — Surge Prediction Engine, math reference
- **Demand:** `N ~ NegBinom(λ, r)`, `log λ = f(cyclical time, weather, events, transit, lags, zone prior)`.
- **Cyclical encoding:** `x_sin = sin(2π·x/period)`, `x_cos = cos(2π·x/period)` for hour (period 24) and day-of-week (period 7).
- **Surge map:** `s = clip(1 + a·softplus(b·(demand/supply − 1)), 1, s_max)` — fit by NLS; compare against a LightGBM learned directly on features.
- **Decay simulation (Phase 2):** coupled mean-field ODEs for `λ, μ, s` with elasticities `α, β, γ` calibrated to observed decay curves; ships only if it beats the Phase-1 baseline.
- **Confidence band:** LightGBM quantile regression at `α = 0.1, 0.5, 0.9` → median + 80% interval per horizon.
- **Recommendation:** `t* = argmin_τ E[price(τ)] + V·E[wait(τ)]` over `[now, now+60min]`.
- **Eval:** direction accuracy @15/30m; precision/recall on `s > 1.25x`; recommender backtest ($ saved, % trips improved).
