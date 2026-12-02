import * as cheerio from 'cheerio';
import { setSourceStatus } from './db.js';
import { taxiFallbackRules } from './config.js';
import type { AdapterResult, Quote, Trip } from './types.js';

const TLC_URL = taxiFallbackRules.source_url;
const RIDEGURU_URL = 'https://ride.guru/estimate/Manhattan';
const RIDEESTIMATE_URL = 'https://rideestimate.com/cities/new-york-us';
const SOCRATA_URL = 'https://data.cityofnewyork.us/resource/yrt9-58g8.json?$limit=1';
const timeout = (ms: number) => AbortSignal.timeout(ms);

let tlcCache: { rules: typeof taxiFallbackRules; at: number } | null = null;

const dollars = (text: string, expression: RegExp, fallback: number) => {
  const match = text.match(expression);
  return match ? Math.round(Number(match[1]) * 100) : fallback;
};

const cents = (text: string, expression: RegExp, fallback: number) => {
  const match = text.match(expression);
  return match ? Math.round(Number(match[1])) : fallback;
};

export async function scrapeTlcRules() {
  if (tlcCache && Date.now() - tlcCache.at < 6 * 60 * 60 * 1000) return tlcCache.rules;
  if (process.env.RODEO_OFFLINE === '1') {
    setSourceStatus('tlc-web', 'fallback', 'Offline mode: using verified snapshot.');
    return taxiFallbackRules;
  }
  try {
    const response = await fetch(TLC_URL, { signal: timeout(3500), headers: { 'user-agent': 'RodeoHackathonDemo/2.0 (+local demo)' } });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const $ = cheerio.load(await response.text());
    const text = $('main, #main, body').text().replace(/\s+/g, ' ');
    if (!/Standard Metered Fare/i.test(text)) throw new Error('expected TLC fare heading not found');
    const rules = {
      ...taxiFallbackRules,
      flag_drop_cents: dollars(text, /\$([0-9.]+) initial charge/i, taxiFallbackRules.flag_drop_cents),
      unit_cents: cents(text, /Plus \$?([0-9.]+|\.\d+) cents? per 1\/5 mile/i, taxiFallbackRules.unit_cents),
      night_surcharge_cents: dollars(text, /Plus \$([0-9.]+) overnight surcharge/i, taxiFallbackRules.night_surcharge_cents),
      peak_surcharge_cents: dollars(text, /Plus \$([0-9.]+) rush hour surcharge/i, taxiFallbackRules.peak_surcharge_cents),
      jfk_manhattan_flat_cents: dollars(text, /Manhattan and John F\. Kennedy Airport.*?\$([0-9.]+)/i, taxiFallbackRules.jfk_manhattan_flat_cents),
      verified_at: new Date().toISOString()
    };
    tlcCache = { rules, at: Date.now() };
    setSourceStatus('tlc-web', 'ok', 'Official fare page parsed and cached.', true);
    return rules;
  } catch (error) {
    setSourceStatus('tlc-web', 'fallback', error instanceof Error ? error.message : 'unknown error');
    return taxiFallbackRules;
  }
}

function cookieFrom(response: Response) {
  const anyHeaders = response.headers as Headers & { getSetCookie?: () => string[] };
  const raw = anyHeaders.getSetCookie?.() ?? [response.headers.get('set-cookie') ?? ''];
  return raw.map(value => value.split(';')[0]).filter(Boolean).join('; ');
}

function numberFrom(item: Record<string, unknown>, names: string[]) {
  for (const name of names) {
    const value = item[name];
    if (typeof value === 'number') return value;
    if (typeof value === 'string' && Number.isFinite(Number(value))) return Number(value);
  }
  return null;
}

function normalizeRideGuru(data: unknown): AdapterResult['quotes'] {
  const root = data as { fare_estimates?: unknown[] };
  if (!Array.isArray(root?.fare_estimates)) return [];
  const now = new Date().toISOString();
  const results: AdapterResult['quotes'] = [];
  for (const raw of root.fare_estimates) {
    if (!raw || typeof raw !== 'object') continue;
    const item = raw as Record<string, unknown>;
    const service = (item.service ?? {}) as Record<string, unknown>;
    const company = (service.company ?? {}) as Record<string, unknown>;
    const combined = `${String(company.name ?? '')} ${String(service.name ?? '')} ${String(service.type ?? '')}`.toLowerCase();
    const provider = combined.includes('uber') ? 'uber' : combined.includes('lyft') ? 'lyft' : null;
    if (!provider) continue;
    const display = String(service.name ?? (provider === 'uber' ? 'UberX' : 'Lyft'));
    const lowerDisplay = display.toLowerCase();
    const tier = provider === 'uber'
      ? lowerDisplay.includes('black') ? 'uber_black' : lowerDisplay.includes('xl') ? 'uber_xl' : lowerDisplay.includes('comfort') ? 'uber_comfort' : 'uberx'
      : lowerDisplay.includes('black') ? 'lyft_black' : lowerDisplay.includes('xl') || lowerDisplay.includes('plus') ? 'lyft_xl' : lowerDisplay.includes('comfort') ? 'lyft_extra_comfort' : 'lyft_standard';
    const low = numberFrom(item, ['low_estimate', 'min_fare', 'fare_low', 'low']);
    const high = numberFrom(item, ['high_estimate', 'max_fare', 'fare_high', 'high']);
    const total = numberFrom(item, ['fare', 'total_fare', 'estimate']);
    const lowCents = Math.round((low ?? total ?? 0) * 100);
    const highCents = Math.round((high ?? total ?? 0) * 100);
    if (lowCents <= 0 || highCents <= 0) continue;
    results.push({
      provider, tier, tier_display: display, price_low_cents: Math.min(lowCents, highCents), price_high_cents: Math.max(lowCents, highCents),
      currency: 'USD', quality: 'SCRAPED_ESTIMATE', surge_multiplier: null, eta_pickup_s: 360,
      expires_at: new Date(Date.now() + 90_000).toISOString(),
      source: { name: 'rideguru-web', url: RIDEGURU_URL, observed_at: now, stale_after_s: 90, note: 'Public web estimate; confirm final price in provider app.' }
    });
  }
  return results;
}

export async function scrapeRideGuru(trip: Trip): Promise<AdapterResult> {
  if (process.env.RODEO_OFFLINE === '1') {
    setSourceStatus('rideguru-web', 'fallback', 'Offline mode: using ride-hail models.');
    return { quotes: [], status: 'fallback', detail: 'offline mode' };
  }
  try {
    const page = await fetch(RIDEGURU_URL, { signal: timeout(2500), headers: { 'user-agent': 'Mozilla/5.0 RodeoDemo/2.0' } });
    if (!page.ok) throw new Error(`fare page HTTP ${page.status}`);
    const cookie = cookieFrom(page);
    const csrf = /csrftoken=([^;]+)/.exec(cookie)?.[1];
    if (!csrf) throw new Error('fare page did not issue a CSRF token');
    const body = {
      start: `${trip.pickup.lat},${trip.pickup.lng}`, end: `${trip.dropoff.lat},${trip.dropoff.lng}`,
      start_a: trip.pickup.label, end_a: trip.dropoff.label,
      distance: trip.route.distance_m, duration: trip.route.duration_traffic_s
    };
    const response = await fetch('https://ride.guru/api/fares.json', {
      method: 'POST', signal: timeout(2500),
      headers: { 'content-type': 'application/json', accept: 'application/json', cookie, 'x-csrftoken': csrf, referer: RIDEGURU_URL, 'user-agent': 'Mozilla/5.0 RodeoDemo/2.0' },
      body: JSON.stringify(body)
    });
    if (!response.ok) throw new Error(`fare request HTTP ${response.status}`);
    const quotes = normalizeRideGuru(await response.json());
    if (!quotes.length) throw new Error('public page returned no usable Uber/Lyft estimates');
    setSourceStatus('rideguru-web', 'ok', `${quotes.length} route estimates normalized.`, true);
    return { quotes, status: 'ok', detail: `${quotes.length} public web estimates` };
  } catch (error) {
    const detail = error instanceof Error ? error.message : 'unknown error';
    setSourceStatus('rideguru-web', 'fallback', detail);
    return { quotes: [], status: 'fallback', detail };
  }
}

const rideEstimateCache = new Map<string, { result: AdapterResult; at: number }>();

export async function scrapeRideEstimate(trip: Trip): Promise<AdapterResult> {
  if (process.env.RODEO_OFFLINE === '1') {
    setSourceStatus('rideestimate-web', 'fallback', 'Offline mode: using ride-hail models.');
    return { quotes: [], status: 'fallback', detail: 'offline mode' };
  }
  const cacheKey = `${trip.pickup.lat.toFixed(4)},${trip.pickup.lng.toFixed(4)}:${trip.dropoff.lat.toFixed(4)},${trip.dropoff.lng.toFixed(4)}`;
  const cached = rideEstimateCache.get(cacheKey);
  if (cached && Date.now() - cached.at < 5 * 60_000) return cached.result;
  try {
    const generated = await fetch('https://rideestimate.com/api/estimates', {
      method: 'POST', signal: timeout(3200),
      headers: { 'content-type': 'application/json', accept: 'application/json', referer: RIDEESTIMATE_URL, 'user-agent': 'Mozilla/5.0 RodeoDemo/2.0' },
      body: JSON.stringify({ origin: trip.pickup.label, destination: trip.dropoff.label, is_private: 1, slug: 'new-york-us' })
    });
    if (!generated.ok) throw new Error(`estimate form HTTP ${generated.status}`);
    const { slug } = await generated.json() as { slug?: string };
    if (!slug || !/^[A-Za-z0-9_-]+$/.test(slug)) throw new Error('estimate form returned no usable result URL');
    const resultUrl = `${RIDEESTIMATE_URL}/${slug}`;
    const page = await fetch(resultUrl, { signal: timeout(1800), headers: { 'user-agent': 'Mozilla/5.0 RodeoDemo/2.0' } });
    if (!page.ok) throw new Error(`result page HTTP ${page.status}`);
    const $ = cheerio.load(await page.text());
    const now = new Date().toISOString();
    const tierMap: Record<string, { provider: 'uber' | 'lyft'; tier: string; display: string }> = {
      uberx: { provider: 'uber', tier: 'uberx', display: 'UberX' },
      'uber comfort': { provider: 'uber', tier: 'uber_comfort', display: 'Comfort' },
      uberxl: { provider: 'uber', tier: 'uber_xl', display: 'UberXL' },
      'uber black': { provider: 'uber', tier: 'uber_black', display: 'Black' },
      lyft: { provider: 'lyft', tier: 'lyft_standard', display: 'Lyft' },
      'lyft extra comfort': { provider: 'lyft', tier: 'lyft_extra_comfort', display: 'Extra Comfort' },
      'lyft xl': { provider: 'lyft', tier: 'lyft_xl', display: 'Lyft XL' },
      'lyft black': { provider: 'lyft', tier: 'lyft_black', display: 'Lyft Black' }
    };
    const quotes: AdapterResult['quotes'] = [];
    $('li').each((_index, element) => {
      const label = $(element).find('strong').first().text().replace(':', '').trim().toLowerCase();
      const mapped = tierMap[label];
      const price = Number($(element).text().match(/\$([0-9]+(?:\.[0-9]+)?)/)?.[1]);
      if (!mapped || !Number.isFinite(price) || price <= 0) return;
      const priceCents = Math.round(price * 100);
      quotes.push({
        provider: mapped.provider, tier: mapped.tier, tier_display: mapped.display,
        price_low_cents: Math.round(priceCents * .9 / 25) * 25, price_high_cents: Math.round(priceCents * 1.1 / 25) * 25,
        currency: 'USD', quality: 'SCRAPED_ESTIMATE', surge_multiplier: null, eta_pickup_s: mapped.provider === 'uber' ? 300 : 360,
        expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
        source: { name: 'rideestimate-web', url: resultUrl, observed_at: now, stale_after_s: 300, note: 'Route-specific public web estimate; not provider inventory. Confirm in app.' }
      });
    });
    if (quotes.length < 2) throw new Error('result page contained no usable ride-hail estimates');
    const result: AdapterResult = { quotes, status: 'ok', detail: `${quotes.length} route estimates scraped` };
    rideEstimateCache.set(cacheKey, { result, at: Date.now() });
    setSourceStatus('rideestimate-web', 'ok', result.detail, true);
    return result;
  } catch (error) {
    const detail = error instanceof Error ? error.message : 'unknown error';
    setSourceStatus('rideestimate-web', 'fallback', detail);
    return { quotes: [], status: 'fallback', detail };
  }
}

export async function checkSocrataAvailability() {
  if (process.env.RODEO_OFFLINE === '1') {
    setSourceStatus('tlc-socrata-2020', 'fallback', 'Offline mode; historical calibration probe skipped.');
    return;
  }
  try {
    const response = await fetch(SOCRATA_URL, { signal: timeout(2500), headers: { accept: 'application/json' } });
    const type = response.headers.get('content-type') ?? '';
    if (!response.ok || !type.includes('json')) throw new Error(`HTTP ${response.status}; ${type || 'unknown content type'}`);
    const rows = await response.json() as unknown[];
    setSourceStatus('tlc-socrata-2020', 'ok', `${rows.length} probe row returned; historical calibration only.`, true);
  } catch (error) {
    setSourceStatus('tlc-socrata-2020', 'fallback', error instanceof Error ? error.message : 'unknown error');
  }
}
