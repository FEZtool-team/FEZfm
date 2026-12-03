// Fault-zone profiles from data/zones.json, written by `fezfm export`
// (collector/fezfm/zones.py). Each zone's events are projected onto the
// zone trace: x is the distance from the trace's first vertex in km, the
// same measure Faultiuo's time and depth sections use.

export interface ZoneEvent {
  t: string; // ISO UTC
  lat: number;
  lon: number;
  d: number | null; // depth km
  m: number | null; // magnitude
  x: number; // along-trace km
}

export interface ZoneProfile {
  name: string;
  region: string;
  source: string | null;
  width_km: number;
  approximate: boolean;
  trace: [number, number][];
  seg_km: number[]; // cumulative km at each trace vertex, the section kinks
  length_km: number;
  n: number;
  largest: number | null;
  t_min: string | null;
  t_max: string | null;
  d_max: number;
  events: ZoneEvent[];
}

export interface ZonesPayload {
  generated_at: string;
  zones: ZoneProfile[];
}

export const useZones = () => usePublicData<ZonesPayload>("zones", "zones.json");
