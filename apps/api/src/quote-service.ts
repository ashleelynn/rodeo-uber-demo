import { randomUUID } from 'node:crypto';
import { estimateTaxiFare, finalizeQuotes, modeledRidehailQuotes } from './faremath.js';
import { saveQuoteRequest } from './db.js';
import { resolveTrip } from './route.js';
import { scrapeRideEstimate, scrapeRideGuru, scrapeTlcRules } from './scrapers.js';
import type { Point, Quote } from './types.js';

export async function createQuoteRequest(input: { pickup: Point; dropoff: Point; device_id?: string }) {
  const trip = resolveTrip(input.pickup, input.dropoff);
  const [tlcRules, rideGuru, rideEstimate] = await Promise.all([scrapeTlcRules(), scrapeRideGuru(trip), scrapeRideEstimate(trip)]);
  const taxi = estimateTaxiFare(trip, tlcRules);
  const taxiQuote: Omit<Quote, 'id' | 'booking' | 'savings_vs_max_comparable_cents'> = {
    provider: 'curb', tier: 'taxi', tier_display: 'NYC Taxi', price_low_cents: taxi.low_cents, price_high_cents: taxi.high_cents,
    currency: 'USD', quality: 'MODELED', surge_multiplier: null,
    eta_pickup_s: 420, expires_at: new Date(Date.now() + 90_000).toISOString(),
    source: { name: tlcRules.verified_at === '2026-07-18' ? 'tlc-verified-snapshot' : 'tlc-web-rules', url: tlcRules.source_url, observed_at: tlcRules.verified_at, stale_after_s: 21600, note: 'Official scraped meter rules applied to simulated route time and distance.' }
  };
  const modeled = [...modeledRidehailQuotes(trip, 'uber'), ...modeledRidehailQuotes(trip, 'lyft')];
  const scrapedByTier = new Map([...rideEstimate.quotes, ...rideGuru.quotes].map(q => [`${q.provider}:${q.tier}`, q]));
  const ridehail = modeled.map(q => scrapedByTier.get(`${q.provider}:${q.tier}`) ?? q);
  const quotes = finalizeQuotes([taxiQuote, ...ridehail]);
  const id = randomUUID();
  const response = saveQuoteRequest(id, input.device_id, trip, quotes);
  return { ...response, adapter_status: {
    rideguru: rideGuru.status, rideguru_detail: rideGuru.detail,
    rideestimate: rideEstimate.status, rideestimate_detail: rideEstimate.detail,
    route: 'simulated'
  } };
}
