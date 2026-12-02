import { randomUUID } from 'node:crypto';
import { ridehailCards, taxiFallbackRules } from './config.js';
import type { Provider, Quote, Trip } from './types.js';

type TaxiRules = typeof taxiFallbackRules;
const round25 = (cents: number) => Math.round(cents / 25) * 25;
const isManhattan = (zone: string) => ['lower-manhattan', 'midtown', 'upper-manhattan'].includes(zone);

export function estimateTaxiFare(trip: Trip, rules: TaxiRules = taxiFallbackRules, departAt = new Date(trip.requested_at)) {
  const miles = trip.route.distance_m / 1609.344;
  const minutes = trip.route.duration_traffic_s / 60;
  const slowMinutes = Math.max(0, minutes - (miles / rules.slow_speed_mph) * 60);
  const parts: { label: string; cents: number }[] = [];
  const jfkFlat = (trip.pickup.zone_id === 'jfk' && isManhattan(trip.dropoff.zone_id)) || (trip.dropoff.zone_id === 'jfk' && isManhattan(trip.pickup.zone_id));
  const local = new Date(departAt.toLocaleString('en-US', { timeZone: 'America/New_York' }));
  const hour = local.getHours();
  const weekday = local.getDay() >= 1 && local.getDay() <= 5;
  const rush = weekday && hour >= 16 && hour < 20;
  if (jfkFlat) {
    parts.push({ label: 'JFK–Manhattan flat fare', cents: rules.jfk_manhattan_flat_cents });
    if (rush) parts.push({ label: 'JFK rush surcharge', cents: rules.jfk_rush_extra_cents });
  } else {
    parts.push({ label: 'Initial charge', cents: rules.flag_drop_cents });
    parts.push({ label: 'Metered distance/time', cents: rules.unit_cents * (Math.ceil(miles / rules.unit_miles) + Math.floor(slowMinutes)) });
    if (rush) parts.push({ label: 'Rush hour', cents: rules.peak_surcharge_cents });
  }
  parts.push({ label: 'MTA State surcharge', cents: rules.mta_state_surcharge_cents });
  parts.push({ label: 'Improvement surcharge', cents: rules.improvement_surcharge_cents });
  if (hour >= 20 || hour < 6) parts.push({ label: 'Night surcharge', cents: rules.night_surcharge_cents });
  if (isManhattan(trip.pickup.zone_id) || isManhattan(trip.dropoff.zone_id)) parts.push({ label: 'Congestion surcharge', cents: rules.congestion_surcharge_cents });
  if (trip.pickup.zone_id === 'lower-manhattan' || trip.dropoff.zone_id === 'lower-manhattan') parts.push({ label: 'CRZ toll', cents: rules.crz_toll_cents });
  if (trip.pickup.zone_id === 'jfk') parts.push({ label: 'Airport access fee', cents: rules.airport_access_fee_cents });
  if (trip.pickup.zone_id === 'lga') {
    parts.push({ label: 'Airport access fee', cents: rules.airport_access_fee_cents });
    parts.push({ label: 'LGA surcharge', cents: rules.lga_surcharge_cents });
  }
  const total = parts.reduce((sum, p) => sum + p.cents, 0) + (trip.route.tolls_cents ?? 0);
  return { low_cents: round25(total * .95), high_cents: round25(total * 1.1), breakdown: parts };
}

function demandMultiplier(trip: Trip, provider: Provider, at = new Date(trip.requested_at)) {
  const hour = Number(new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: 'numeric', hour12: false }).format(at)) % 24;
  const weekend = [0, 6].includes(at.getDay());
  let multiplier = 1;
  if ((hour >= 7 && hour < 10) || (hour >= 16 && hour < 20)) multiplier += .18;
  if (weekend && (hour >= 22 || hour < 2)) multiplier += .22;
  if (['jfk', 'lga'].includes(trip.pickup.zone_id)) multiplier += .08;
  if (provider === 'uber') multiplier += .02;
  return Math.round(multiplier * 10) / 10;
}

export function modeledRidehailQuotes(trip: Trip, provider: 'uber' | 'lyft'): Omit<Quote, 'id' | 'booking' | 'savings_vs_max_comparable_cents'>[] {
  const card = ridehailCards[provider];
  const miles = trip.route.distance_m / 1609.344;
  const minutes = trip.route.duration_traffic_s / 60;
  const demand = demandMultiplier(trip, provider);
  const base = Math.max(card.min_fare_cents, card.base_cents + miles * card.per_mile_cents + minutes * card.per_min_cents + card.booking_fee_cents);
  const observed = new Date().toISOString();
  return Object.entries(card.tiers).map(([tier, [display, tierMultiplier]]) => {
    const estimate = base * tierMultiplier * demand;
    return {
      provider, tier, tier_display: display, currency: 'USD', quality: 'MODELED',
      price_low_cents: round25(estimate * .9), price_high_cents: round25(estimate * 1.12),
      surge_multiplier: demand < 1.05 ? null : demand,
      eta_pickup_s: provider === 'uber' ? 300 : 360,
      expires_at: new Date(Date.now() + 90_000).toISOString(),
      source: { name: 'ridehail-model-v2', observed_at: observed, model_version: 'hackathon-2', note: 'Deterministic fallback; confirm in provider app.' }
    };
  });
}

export function finalizeQuotes(raw: Omit<Quote, 'id' | 'booking' | 'savings_vs_max_comparable_cents'>[]): Quote[] {
  const comparable = raw.filter(q => ['uberx', 'lyft_standard', 'taxi'].includes(q.tier));
  const max = Math.max(...comparable.map(q => q.price_high_cents));
  return raw.map(q => ({
    ...q,
    id: randomUUID(),
    booking: { type: 'DEEPLINK', payload: { handoff_id: null } },
    savings_vs_max_comparable_cents: ['uberx', 'lyft_standard', 'taxi'].includes(q.tier) ? max - q.price_high_cents : null
  }));
}
