export interface GrBin {
  m: number; // bin centre
  n: number; // incremental count
  cum: number; // count at or above the bin
}

export interface GrFit {
  b: number;
  sb: number;
  a: number;
  a_annual?: number;
  mc: number;
  mc_method: string; // "goodness of fit" | "maximum curvature"
  n: number;
  mmin: number;
  mmax: number;
  bins: GrBin[];
  note?: string;
}

export interface OmoriFit {
  p: number;
  c: number; // days
  k: number; // events/day
  sp: number | null;
  n: number;
  t_days: number;
  note?: string;
}

export interface EtasForecast {
  n: number; // expected events
  lo: number; // 95% interval (delta method)
  hi: number;
}

export interface EtasCatalogFit {
  m0: number;
  fixed: { alpha: number; c: number; p: number };
  fit_days: number;
  n_targets: number;
  n_triggers: number;
  params: { mu: number; k: number; alpha: number; c: number; p: number };
  se: { mu: number | null; k: number | null; alpha: number | null; c: number | null; p: number | null };
  forecast: Record<string, EtasForecast>;
  note?: string;
}

export interface SequenceStat {
  id: string;
  t: string;
  lat: number;
  lon: number;
  mag: number;
  place?: string;
  region: boolean; // legacy flag from the collector; not shown
  n: number;
  r_km: number;
  t_days: number;
  floor: number;
  omori: OmoriFit | null;
  t_hours: number[];
  /** Per-sequence ETAS forecast (no background term), keyed by horizon in days. */
  etas?: Record<string, EtasForecast> | null;
}

export interface StatsPayload {
  n: number;
  window_days: number;
  /** Events inside a monitored fault zone, and their GR fit. */
  zones?: { n: number; gr: GrFit | null };
  world: { n: number; gr: GrFit | null; collection_floor: number };
  sequences: SequenceStat[];
  etas?: EtasCatalogFit | null;
}

/** data/stats.json, from the prerender payload where there is one. */
export const useStats = () => usePublicData<StatsPayload>("stats", "stats.json");

/** Human labels for the Mc selection method, kept short for stat cards. */
export const mcMethodLabel = (m: string) => (m === "goodness of fit" ? "goodness of fit" : "max. curvature");
