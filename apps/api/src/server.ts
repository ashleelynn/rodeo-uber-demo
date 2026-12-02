import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import Fastify from 'fastify';
import cors from '@fastify/cors';
import fastifyStatic from '@fastify/static';
import { z } from 'zod';
import { demoLocations } from './config.js';
import { createQuoteRequest } from './quote-service.js';
import { checkSocrataAvailability, scrapeTlcRules } from './scrapers.js';
import { db, getQuote, getQuoteRequest, listSourceStatus } from './db.js';

const app = Fastify({ logger: { level: process.env.LOG_LEVEL ?? 'info' } });
await app.register(cors, { origin: process.env.CORS_ORIGINS?.split(',') ?? true });
await app.register(fastifyStatic, { root: resolve('uploads'), prefix: '/uploads/' });

const frontendHtml = readFileSync(resolve('Rodeo Landing.dc.html'), 'utf8');
const frontendRuntime = readFileSync(resolve('support.js'), 'utf8');
app.get('/', async (_request, reply) => reply.type('text/html; charset=utf-8').send(frontendHtml));
app.get('/support.js', async (_request, reply) => reply.type('application/javascript; charset=utf-8').send(frontendRuntime));

const point = z.object({ lat: z.number().min(-90).max(90), lng: z.number().min(-180).max(180), label: z.string().min(1).max(160) });
const quoteBody = z.object({ pickup: point, dropoff: point, device_id: z.string().max(120).optional() });
const liveRouteQuery = z.object({
  plat: z.coerce.number().min(-90).max(90),
  plng: z.coerce.number().min(-180).max(180),
  dlat: z.coerce.number().min(-90).max(90),
  dlng: z.coerce.number().min(-180).max(180)
});

app.get('/health', async () => ({ status: 'ok', time: new Date().toISOString() }));
app.get('/ready', async (_request, reply) => {
  try {
    db.prepare('SELECT 1').get();
    return { status: 'ready', database: 'sqlite', scrapers_required: false };
  } catch {
    return reply.code(503).send({ status: 'not_ready' });
  }
});
app.get('/v1/demo-locations', async () => ({ locations: demoLocations }));
app.get('/v1/data-sources', async () => ({
  sources: listSourceStatus(),
  policy: 'Public web data is opportunistic. All failures are isolated and fall back to labeled models.',
  current_hvfhv_note: 'Current TLC HVFHV trip records are published as monthly Parquet files; Socrata probe is historical calibration only.'
}));

app.get('/v1/routes/live', async (request, reply) => {
  const parsed = liveRouteQuery.safeParse(request.query);
  if (!parsed.success) return reply.code(400).send({ error: 'INVALID_COORDINATES' });
  const { plat, plng, dlat, dlng } = parsed.data;
  const fallbackDistance = Math.max(800, Math.round(Math.hypot((dlat - plat) * 111_000, (dlng - plng) * 84_000) * 1.25));
  try {
    const coordinates = `${plng},${plat};${dlng},${dlat}`;
    const url = `https://router.project-osrm.org/route/v1/driving/${coordinates}?overview=full&geometries=geojson&steps=false`;
    const response = await fetch(url, {
      headers: { 'user-agent':'rodeo-hackathon-demo/2.0' },
      signal:AbortSignal.timeout(5000)
    });
    if (!response.ok) throw new Error(`OSRM ${response.status}`);
    const data = await response.json() as {
      code?: string;
      routes?: Array<{ distance:number; duration:number; geometry:{ type:'LineString'; coordinates:number[][] } }>;
    };
    const route = data.routes?.[0];
    if (data.code !== 'Ok' || !route?.geometry?.coordinates?.length) throw new Error('OSRM route missing');
    return {
      source:'osrm', quality:'ROUTED', distance_m:Math.round(route.distance), duration_s:Math.round(route.duration),
      geometry:route.geometry
    };
  } catch (error) {
    request.log.warn({ error }, 'OSRM unavailable; returning drawable fallback');
    return {
      source:'straight-line-fallback', quality:'SIMULATED', distance_m:fallbackDistance,
      duration_s:Math.round(fallbackDistance / 1000 / 22 * 3600 + 240),
      geometry:{ type:'LineString', coordinates:[[plng, plat], [dlng, dlat]] }
    };
  }
});

app.post('/v1/quote-requests', async (request, reply) => {
  const parsed = quoteBody.safeParse(request.body);
  if (!parsed.success) return reply.code(400).send({ error: 'INVALID_REQUEST', details: parsed.error.flatten() });
  try {
    return await createQuoteRequest(parsed.data);
  } catch (error) {
    if (error instanceof Error && error.message === 'OUTSIDE_SERVICE_AREA') return reply.code(422).send({ error: 'OUTSIDE_SERVICE_AREA' });
    request.log.error(error);
    return reply.code(500).send({ error: 'QUOTE_FAILED' });
  }
});

app.get('/v1/quote-requests/:id', async (request, reply) => {
  const { id } = request.params as { id: string };
  const result = getQuoteRequest(id);
  return result ?? reply.code(404).send({ error: 'NOT_FOUND' });
});

app.post('/v1/handoffs', async (request, reply) => {
  const parsed = z.object({ quote_id: z.string().uuid() }).safeParse(request.body);
  if (!parsed.success) return reply.code(400).send({ error: 'INVALID_REQUEST' });
  const quote = getQuote(parsed.data.quote_id);
  if (!quote) return reply.code(404).send({ error: 'QUOTE_NOT_FOUND' });
  const trip = JSON.parse(String(quote.trip_json));
  const params = new URLSearchParams({
    'pickup[latitude]': String(trip.pickup.lat), 'pickup[longitude]': String(trip.pickup.lng),
    'dropoff[latitude]': String(trip.dropoff.lat), 'dropoff[longitude]': String(trip.dropoff.lng)
  });
  const provider = String(quote.provider);
  const url = provider === 'uber' ? `https://m.uber.com/ul/?action=setPickup&${params}`
    : provider === 'lyft' ? `https://ride.lyft.com/ridetype?${params}` : 'https://gocurb.com/';
  const id = randomUUID();
  db.prepare('INSERT INTO handoffs(id,quote_id,provider,url,created_at,opened_at) VALUES(?,?,?,?,?,?)')
    .run(id, parsed.data.quote_id, provider, url, new Date().toISOString(), new Date().toISOString());
  return { id, url, provider, note: 'Provider shows the final bookable price.' };
});

app.post('/v1/handoffs/:id/feedback', async (request, reply) => {
  const body = z.object({ result: z.enum(['matched', 'higher', 'lower']), actual_price_cents: z.number().int().positive().optional() }).safeParse(request.body);
  if (!body.success) return reply.code(400).send({ error: 'INVALID_REQUEST' });
  const { id } = request.params as { id: string };
  const handoff = db.prepare(`SELECT h.provider, h.quote_id, q.low_cents, q.high_cents, q.tier, qr.pickup_zone
    FROM handoffs h JOIN quotes q ON q.id=h.quote_id JOIN quote_requests qr ON qr.id=q.request_id WHERE h.id=?`).get(id) as
    { provider: string; quote_id: string; low_cents: number; high_cents: number; tier: string; pickup_zone: string } | undefined;
  if (!handoff) return reply.code(404).send({ error: 'NOT_FOUND' });
  const result = db.prepare('UPDATE handoffs SET feedback=?, actual_price_cents=? WHERE id=?').run(body.data.result, body.data.actual_price_cents ?? null, id);
  if (body.data.actual_price_cents && handoff.provider !== 'curb') {
    const modeledMidpoint = (handoff.low_cents + handoff.high_cents) / 2;
    const multiplier = Math.min(5, Math.max(1, body.data.actual_price_cents / modeledMidpoint));
    db.prepare(`INSERT INTO surge_observations(zone_id,provider,tier,multiplier,source,observed_at) VALUES(?,?,?,?,?,?)`)
      .run(handoff.pickup_zone, handoff.provider, handoff.tier, multiplier, 'receipt', new Date().toISOString());
  }
  return { status: 'recorded', calibration_observation_created: Boolean(result.changes && body.data.actual_price_cents && handoff.provider !== 'curb') };
});

app.get('/v1/surge/history', async (request) => {
  const query = z.object({ zone: z.string().default('midtown'), window: z.string().default('24h') }).parse(request.query);
  const hours = Math.min(168, Math.max(1, Number.parseInt(query.window) || 24));
  const since = new Date(Date.now() - hours * 3600_000).toISOString();
  const rows = db.prepare(`SELECT provider, observed_at AS t, ROUND(AVG(multiplier),2) AS m
    FROM surge_observations WHERE zone_id=? AND observed_at>=? GROUP BY provider, strftime('%Y-%m-%dT%H:%M:00', observed_at) ORDER BY observed_at`).all(query.zone, since) as { provider: string; t: string; m: number }[];
  return { zone: query.zone, series: { uber: rows.filter(r => r.provider === 'uber'), lyft: rows.filter(r => r.provider === 'lyft') } };
});

app.get('/v1/surge/typical', async (request) => {
  const { zone = 'midtown' } = request.query as { zone?: string };
  const grid = (provider: 'uber' | 'lyft') => Array.from({ length: 7 }, (_, day) => Array.from({ length: 24 }, (_, hour) => {
    let m = 1 + (provider === 'uber' ? .02 : 0);
    if ((hour >= 7 && hour < 10) || (hour >= 16 && hour < 20)) m += .18;
    if ([0, 6].includes(day) && (hour >= 22 || hour < 2)) m += .22;
    return Math.round(m * 10) / 10;
  }));
  return { zone, source: 'seeded-demand-prior-v2', uber: grid('uber'), lyft: grid('lyft') };
});

async function proxyPrediction(path: string, query: string) {
  const setting = db.prepare("SELECT value FROM settings WHERE key='prediction_url'").get() as { value: string } | undefined;
  const predictionUrl = process.env.PREDICTION_URL ?? setting?.value ?? 'http://127.0.0.1:8321';
  try {
    const response = await fetch(`${predictionUrl.replace(/\/$/, '')}${path}?${query}`, { signal: AbortSignal.timeout(3000) });
    return response.ok ? await response.json() : null;
  } catch { return null; }
}

app.get('/v1/forecast', async (request) => {
  const proxied = await proxyPrediction('/v1/forecast', new URLSearchParams(request.query as Record<string, string>).toString());
  return proxied ?? { mode: 'history_only', horizons: [], generated_at: new Date().toISOString(), model_version: 'stub-0' };
});

app.get('/v1/recommendation', async (request, reply) => {
  const { quote_request_id } = request.query as { quote_request_id?: string };
  if (!quote_request_id) return reply.code(400).send({ error: 'quote_request_id required' });
  const proxied = await proxyPrediction('/v1/recommendation', new URLSearchParams({ quote_request_id }).toString());
  if (proxied) return proxied;
  const result = getQuoteRequest(quote_request_id);
  if (!result) return reply.code(404).send({ error: 'NOT_FOUND' });
  const taxi = result.quotes.find((q: { tier: string }) => q.tier === 'taxi');
  return { mode: 'history_only', verdict: null, curb_baseline_cents: taxi?.price_high_cents ?? null, model_version: 'stub-0' };
});

app.post('/internal/v1/forecast-router', async (request, reply) => {
  const expected = process.env.INTERNAL_API_KEY;
  if (!expected || request.headers['x-internal-api-key'] !== expected) return reply.code(401).send({ error: 'UNAUTHORIZED' });
  const parsed = z.object({ target_url: z.string().url() }).safeParse(request.body);
  if (!parsed.success) return reply.code(400).send({ error: 'INVALID_REQUEST' });
  db.prepare("INSERT INTO settings(key,value) VALUES('prediction_url',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value").run(parsed.data.target_url);
  return { status: 'configured' };
});

app.setNotFoundHandler((request, reply) => {
  return reply.code(404).send({ error: 'NOT_FOUND' });
});

const port = Number(process.env.PORT ?? 3000);
await app.listen({ port, host: process.env.HOST ?? '127.0.0.1' });
void Promise.allSettled([scrapeTlcRules(), checkSocrataAvailability()]);

export { app };
