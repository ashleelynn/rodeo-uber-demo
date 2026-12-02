import assert from 'node:assert/strict';
import { before, test } from 'node:test';

process.env.RODEO_OFFLINE = '1';
process.env.RODEO_DB_PATH = '.data/rodeo-test.sqlite';

const { resolveTrip } = await import('../apps/api/src/route.js');
const { estimateTaxiFare, finalizeQuotes, modeledRidehailQuotes } = await import('../apps/api/src/faremath.js');
const { createQuoteRequest } = await import('../apps/api/src/quote-service.js');
const { db, getQuoteRequest } = await import('../apps/api/src/db.js');

const timesSquare = { lat: 40.758, lng: -73.9855, label: 'Times Square' };
const jfk = { lat: 40.6413, lng: -73.7781, label: 'JFK Airport' };
const barclays = { lat: 40.6826, lng: -73.9754, label: 'Barclays Center' };

before(() => {
  db.exec('DELETE FROM surge_observations; DELETE FROM quotes; DELETE FROM quote_requests; DELETE FROM source_status;');
});

test('Manhattan to JFK applies the official flat fare', () => {
  const trip = resolveTrip(timesSquare, jfk, new Date('2026-07-14T17:00:00-04:00'));
  const result = estimateTaxiFare(trip, undefined, new Date('2026-07-14T17:00:00-04:00'));
  assert.ok(result.breakdown.some(part => part.label === 'JFK–Manhattan flat fare' && part.cents === 7000));
  assert.ok(result.breakdown.some(part => part.label === 'JFK rush surcharge'));
});

test('Brooklyn to JFK stays metered', () => {
  const trip = resolveTrip(barclays, jfk, new Date('2026-07-14T12:00:00-04:00'));
  const result = estimateTaxiFare(trip, undefined, new Date('2026-07-14T12:00:00-04:00'));
  assert.equal(result.breakdown.some(part => part.label === 'JFK–Manhattan flat fare'), false);
  assert.ok(result.breakdown.some(part => part.label === 'Metered distance/time'));
});

test('ride-hail fallback creates four labeled tiers per provider', () => {
  const trip = resolveTrip(timesSquare, barclays);
  const uber = modeledRidehailQuotes(trip, 'uber');
  const lyft = modeledRidehailQuotes(trip, 'lyft');
  assert.equal(uber.length, 4);
  assert.equal(lyft.length, 4);
  assert.ok([...uber, ...lyft].every(quote => quote.quality === 'MODELED'));
});

test('savings are computed only for the comparable set', () => {
  const trip = resolveTrip(timesSquare, barclays);
  const raw = [...modeledRidehailQuotes(trip, 'uber'), ...modeledRidehailQuotes(trip, 'lyft')];
  const quotes = finalizeQuotes(raw);
  const uberx = quotes.find(q => q.tier === 'uberx');
  const black = quotes.find(q => q.tier === 'uber_black');
  assert.equal(typeof uberx?.savings_vs_max_comparable_cents, 'number');
  assert.equal(black?.savings_vs_max_comparable_cents, null);
});

test('offline quote request returns nine rows and persists response', async () => {
  const response = await createQuoteRequest({ pickup: timesSquare, dropoff: jfk, device_id: 'test-device' });
  assert.equal(response.quotes.length, 9);
  assert.ok(response.quotes.every(q => ['MODELED', 'SCRAPED_ESTIMATE'].includes(q.quality)));
  assert.equal(response.quotes.find(q => q.tier === 'taxi')?.surge_multiplier, null);
  assert.equal(getQuoteRequest(response.id)?.quotes.length, 9);
});

test('outside NYC is rejected', () => {
  assert.throws(() => resolveTrip({ lat: 39.9526, lng: -75.1652, label: 'Philadelphia' }, timesSquare), /OUTSIDE_SERVICE_AREA/);
});
