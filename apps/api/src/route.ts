import type { Point, Trip } from './types.js';

const toRad = (value: number) => value * Math.PI / 180;

export function haversineMeters(a: Point, b: Point): number {
  const earth = 6_371_000;
  const dLat = toRad(b.lat - a.lat);
  const dLng = toRad(b.lng - a.lng);
  const x = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return earth * 2 * Math.atan2(Math.sqrt(x), Math.sqrt(1 - x));
}

function zoneFor(point: Point): string {
  if (point.lat < 40.477 || point.lat > 40.95 || point.lng < -74.26 || point.lng > -73.68) return 'outside-nyc';
  if (haversineMeters(point, { lat: 40.6413, lng: -73.7781, label: 'JFK' }) < 4000) return 'jfk';
  if (haversineMeters(point, { lat: 40.7769, lng: -73.874, label: 'LGA' }) < 3000) return 'lga';
  if (point.lng > -73.95) return point.lat > 40.79 ? 'queens-north' : 'queens';
  if (point.lng < -74.02) return 'new-jersey';
  if (point.lat < 40.74 && point.lng > -74.03) return point.lng < -73.99 ? 'lower-manhattan' : 'downtown-brooklyn';
  if (point.lat < 40.79) return 'midtown';
  return 'upper-manhattan';
}

export function resolveTrip(pickup: Point, dropoff: Point, at = new Date()): Trip {
  const pickupZone = zoneFor(pickup);
  const dropoffZone = zoneFor(dropoff);
  if (pickupZone === 'outside-nyc' || dropoffZone === 'outside-nyc') throw new Error('OUTSIDE_SERVICE_AREA');
  const direct = haversineMeters(pickup, dropoff);
  const distance = Math.max(800, Math.round(direct * (direct > 12_000 ? 1.22 : 1.32)));
  const hour = Number(new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: 'numeric', hour12: false }).format(at)) % 24;
  const rush = (hour >= 7 && hour < 10) || (hour >= 16 && hour < 20);
  const speedKph = rush ? 17 : 24;
  const duration = Math.round(distance / 1000 / speedKph * 3600 + 240);
  return {
    pickup: { ...pickup, zone_id: pickupZone },
    dropoff: { ...dropoff, zone_id: dropoffZone },
    route: { distance_m: distance, duration_s: Math.round(duration * 0.88), duration_traffic_s: duration, polyline: '', tolls_cents: null, quality: 'SIMULATED' },
    requested_at: at.toISOString()
  };
}
