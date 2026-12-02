# Rodeo — Scraping-First Hackathon Specification v2.0

## Outcome

Deliver a working local web product today that compares NYC taxi, Uber, and Lyft estimates, records every request, and exposes stable interfaces to the separate prediction system. The demo must keep working when any public website blocks or changes its markup.

## Truth and quality rules

1. Every quote has a `quality`: `SCRAPED_ESTIMATE` or `MODELED`. `LIVE` is prohibited because these sources do not represent bookable provider inventory.
2. A scraped quote includes `source.name`, `source.url`, `source.observed_at`, and `source.stale_after_s`. A modeled quote includes its model version.
3. Taxi rules are refreshed from the official NYC TLC fare page and cached. The checked-in verified snapshot is the fallback.
4. Uber/Lyft route estimates may be scraped only from ordinary public, unauthenticated fare pages. Do not bypass authentication, CAPTCHAs, rate limits, or bot protections. A scraper failure drops into the modeled adapter and never fails the request.
5. Taxi has no surge. Ride-hail `surge_multiplier` is an inferred presentation signal, not a provider claim.
6. The UI clearly calls the values estimates and sends users to provider booking pages to confirm final prices.

## Deploy-today stack

- Node 22+ / TypeScript / Fastify 5
- Built-in SQLite for quote, handoff, scrape-run, and surge telemetry
- Static single-page UI served by the same process
- In-process TTL cache, adapter timeouts, and circuit breakers
- Leaflet 1.9, OpenStreetMap tiles, browser Geolocation, and OSRM demo routing
- No Postgres, Redis, S3, Google Maps, Apple Maps token, or paid keys required for the local demo

These infrastructure services remain production follow-ups. SQLite deliberately removes setup and credential risk for the presentation.

## Data flow

`POST /v1/quote-requests` accepts labeled coordinates. Route distance/time is a transparent Manhattan-distance simulation. In parallel:

- `tlc-web`: scrapes current official taxi rules, then runs meter math. The resulting taxi quote remains `MODELED` because route distance/time is simulated; provenance still records the official rules observation.
- `rideguru-web` and `rideestimate-web`: independently request public fare-estimate pages and normalize returned Uber/Lyft rows. RideGuru wins when both provide the same tier; either may fail without affecting the request.
- `ridehail-model-v2`: supplies provider/tier fallbacks based on route, local time, public NYC driver-pay floors, and seeded demand priors.

Scraped provider rows win over modeled rows for the same tier. The response calculates comparable savings and persists telemetry synchronously to SQLite before returning.

The map is an independent presentation path: the browser watches the user's permitted live coordinates and `GET /v1/routes/live` requests a full driving geometry from the public OSRM demo service. If OSRM times out or fails, the endpoint returns a labeled two-point `SIMULATED` geometry so the demo remains drawable. Price calculations keep their existing simulated route contract and do not misrepresent the map geometry as provider inventory.

## API contracts

- `GET /health`, `GET /ready`
- `GET /v1/demo-locations`
- `GET /v1/routes/live?plat=...&plng=...&dlat=...&dlng=...`
- `POST /v1/quote-requests`
- `GET /v1/quote-requests/:id`
- `POST /v1/handoffs`
- `POST /v1/handoffs/:id/feedback`
- `GET /v1/surge/history?zone=midtown&window=24h`
- `GET /v1/surge/typical?zone=midtown`
- `GET /v1/forecast?...` returns the exact history-only stub
- `GET /v1/recommendation?quote_request_id=...` returns the taxi baseline
- `POST /internal/v1/forecast-router` configures the prediction service; requests use an 800 ms timeout and fall back to local stubs
- `GET /v1/data-sources` exposes scraper health, last success, and fallback state for demo transparency

## Prediction-team boundary

The schemas from v1 remain stable. SQLite tables `quote_requests`, `quotes`, and `surge_observations` are the local training feed. A production worker can export them later without changing product endpoints. The prediction router remains optional and failure-isolated.

## Definition of done today

- The app starts with `npm start` and needs no credentials.
- The map follows a permitted browser location and draws a driving route to any supported typed preset.
- Preset NYC trips return nine quote rows even with the network disabled.
- Successful public-page scrapes visibly replace matching modeled rows.
- All response rows expose provenance; no unavailable price is labeled live.
- Quote, handoff, feedback, and surge telemetry survive restart.
- Forecast/recommendation endpoints work without the prediction service.
- Unit/integration tests cover taxi math, fallback isolation, quote labels, savings, persistence, and stubs.

## Production follow-ups

Obtain written permission for comparison-display data, replace heuristic routing with a licensed route feed, move SQLite to Postgres, add Redis/shared circuit-breakers, add durable exports, and perform mobile deep-link verification. These do not block the local hackathon presentation.
