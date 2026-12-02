export type Provider = 'uber' | 'lyft' | 'curb';
export type Quality = 'SCRAPED_ESTIMATE' | 'MODELED';

export interface Point {
  lat: number;
  lng: number;
  label: string;
}

export interface Trip {
  pickup: Point & { zone_id: string };
  dropoff: Point & { zone_id: string };
  route: {
    distance_m: number;
    duration_s: number;
    duration_traffic_s: number;
    polyline: string;
    tolls_cents: number | null;
    quality: 'SIMULATED';
  };
  requested_at: string;
}

export interface QuoteSource {
  name: string;
  url?: string;
  observed_at: string;
  stale_after_s?: number;
  model_version?: string;
  note?: string;
}

export interface Quote {
  id: string;
  provider: Provider;
  tier: string;
  tier_display: string;
  price_low_cents: number;
  price_high_cents: number;
  currency: 'USD';
  quality: Quality;
  surge_multiplier: number | null;
  eta_pickup_s: number;
  expires_at: string;
  booking: { type: 'DEEPLINK'; payload: { handoff_id: string | null } };
  savings_vs_max_comparable_cents: number | null;
  source: QuoteSource;
}

export interface AdapterResult {
  quotes: Omit<Quote, 'id' | 'booking' | 'savings_vs_max_comparable_cents'>[];
  status: 'ok' | 'fallback' | 'failed';
  detail: string;
}
