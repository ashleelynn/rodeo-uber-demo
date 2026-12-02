import { mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import type { Quote, Trip } from './types.js';

const dbPath = resolve(process.env.RODEO_DB_PATH ?? '.data/rodeo.sqlite');
mkdirSync(dirname(dbPath), { recursive: true });
export const db = new DatabaseSync(dbPath);
db.exec(`
  PRAGMA journal_mode = WAL;
  CREATE TABLE IF NOT EXISTS quote_requests (
    id TEXT PRIMARY KEY, device_id TEXT, pickup_zone TEXT, dropoff_zone TEXT,
    trip_json TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL
  );
  CREATE TABLE IF NOT EXISTS quotes (
    id TEXT PRIMARY KEY, request_id TEXT NOT NULL, provider TEXT NOT NULL, tier TEXT NOT NULL,
    low_cents INTEGER NOT NULL, high_cents INTEGER NOT NULL, quality TEXT NOT NULL,
    source_name TEXT NOT NULL, source_observed_at TEXT NOT NULL, created_at TEXT NOT NULL
  );
  CREATE INDEX IF NOT EXISTS quotes_provider_created ON quotes(provider, created_at);
  CREATE TABLE IF NOT EXISTS surge_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, zone_id TEXT NOT NULL, provider TEXT NOT NULL,
    tier TEXT NOT NULL, multiplier REAL NOT NULL, source TEXT NOT NULL, observed_at TEXT NOT NULL
  );
  CREATE TABLE IF NOT EXISTS handoffs (
    id TEXT PRIMARY KEY, quote_id TEXT NOT NULL, provider TEXT NOT NULL, url TEXT NOT NULL,
    feedback TEXT, actual_price_cents INTEGER, created_at TEXT NOT NULL, opened_at TEXT
  );
  CREATE TABLE IF NOT EXISTS source_status (
    source TEXT PRIMARY KEY, status TEXT NOT NULL, detail TEXT NOT NULL,
    last_attempt_at TEXT NOT NULL, last_success_at TEXT
  );
  CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
`);

export function saveQuoteRequest(id: string, deviceId: string | undefined, trip: Trip, quotes: Quote[]) {
  const response = { id, trip, quotes, generated_at: new Date().toISOString() };
  const insertRequest = db.prepare(`INSERT INTO quote_requests
    (id, device_id, pickup_zone, dropoff_zone, trip_json, response_json, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?)`);
  const insertQuote = db.prepare(`INSERT INTO quotes
    (id, request_id, provider, tier, low_cents, high_cents, quality, source_name, source_observed_at, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`);
  const insertSurge = db.prepare(`INSERT INTO surge_observations
    (zone_id, provider, tier, multiplier, source, observed_at) VALUES (?, ?, ?, ?, ?, ?)`);
  const now = new Date().toISOString();
  db.exec('BEGIN');
  try {
    insertRequest.run(id, deviceId ?? null, trip.pickup.zone_id, trip.dropoff.zone_id, JSON.stringify(trip), JSON.stringify(response), now);
    for (const q of quotes) {
      insertQuote.run(q.id, id, q.provider, q.tier, q.price_low_cents, q.price_high_cents, q.quality, q.source.name, q.source.observed_at, now);
      if (q.provider !== 'curb') insertSurge.run(trip.pickup.zone_id, q.provider, q.tier, q.surge_multiplier ?? 1, q.quality.toLowerCase(), q.source.observed_at);
    }
    db.exec('COMMIT');
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
  return response;
}

export function getQuoteRequest(id: string) {
  const row = db.prepare('SELECT response_json FROM quote_requests WHERE id = ?').get(id) as { response_json: string } | undefined;
  return row ? JSON.parse(row.response_json) : null;
}

export function getQuote(quoteId: string) {
  return db.prepare(`SELECT q.*, qr.trip_json FROM quotes q JOIN quote_requests qr ON qr.id=q.request_id WHERE q.id=?`).get(quoteId) as Record<string, unknown> | undefined;
}

export function setSourceStatus(source: string, status: string, detail: string, success = false) {
  const now = new Date().toISOString();
  db.prepare(`INSERT INTO source_status(source,status,detail,last_attempt_at,last_success_at)
    VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET status=excluded.status, detail=excluded.detail,
    last_attempt_at=excluded.last_attempt_at, last_success_at=COALESCE(excluded.last_success_at, source_status.last_success_at)`)
    .run(source, status, detail, now, success ? now : null);
}

export function listSourceStatus() {
  return db.prepare('SELECT * FROM source_status ORDER BY source').all();
}
