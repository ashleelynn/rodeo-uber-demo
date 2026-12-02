export const demoLocations = [
  { id: 'times-square', label: 'Times Square', lat: 40.758, lng: -73.9855, zone_id: 'midtown' },
  { id: 'columbia', label: 'Columbia University', lat: 40.8075, lng: -73.9626, zone_id: 'upper-manhattan' },
  { id: 'jfk', label: 'JFK Airport', lat: 40.6413, lng: -73.7781, zone_id: 'jfk' },
  { id: 'barclays', label: 'Barclays Center', lat: 40.6826, lng: -73.9754, zone_id: 'downtown-brooklyn' },
  { id: 'yankee', label: 'Yankee Stadium', lat: 40.8296, lng: -73.9262, zone_id: 'south-bronx' },
  { id: 'wall-street', label: 'Wall Street', lat: 40.7069, lng: -74.0095, zone_id: 'lower-manhattan' },
  { id: 'lga', label: 'LaGuardia Airport', lat: 40.7769, lng: -73.874, zone_id: 'lga' }
] as const;

export const taxiFallbackRules = {
  flag_drop_cents: 300,
  unit_cents: 70,
  unit_miles: 0.2,
  slow_speed_mph: 12,
  mta_state_surcharge_cents: 50,
  improvement_surcharge_cents: 100,
  night_surcharge_cents: 100,
  peak_surcharge_cents: 250,
  congestion_surcharge_cents: 250,
  crz_toll_cents: 75,
  jfk_manhattan_flat_cents: 7000,
  jfk_rush_extra_cents: 500,
  airport_access_fee_cents: 200,
  lga_surcharge_cents: 500,
  newark_surcharge_cents: 2000,
  verified_at: '2026-07-18',
  source_url: 'https://www.nyc.gov/site/tlc/passengers/taxi-fare.page'
};

export const ridehailCards = {
  uber: {
    base_cents: 350, per_mile_cents: 275, per_min_cents: 68, booking_fee_cents: 325, min_fare_cents: 1200,
    tiers: { uberx: ['UberX', 1], uber_comfort: ['Comfort', 1.25], uber_xl: ['UberXL', 1.55], uber_black: ['Black', 2.2] }
  },
  lyft: {
    base_cents: 325, per_mile_cents: 265, per_min_cents: 66, booking_fee_cents: 350, min_fare_cents: 1150,
    tiers: { lyft_standard: ['Lyft', 1], lyft_extra_comfort: ['Extra Comfort', 1.25], lyft_xl: ['Lyft XL', 1.55], lyft_black: ['Lyft Black', 2.2] }
  }
} as const;
