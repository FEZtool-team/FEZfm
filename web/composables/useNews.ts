import type { Quake } from "~/composables/useQuakes";

export interface NewsMonthInfo {
  month: string; // YYYY-MM, UTC
  events: number;
  zone?: number; // events inside a monitored fault zone
  significant: number;
  sequences: number;
  largest: Quake | null; // largest worldwide event of the month
}

export interface NewsIndex {
  generated_at: string;
  months: NewsMonthInfo[]; // newest first
}

export interface NewsSequence {
  id: string;
  t: string;
  lat: number;
  lon: number;
  mag: number;
  place: string | null;
  region: boolean; // legacy flag from the collector; not shown
  n: number;
  r_km: number;
  t_days: number;
  floor: number;
  /** Modified-Omori fit: rate K/(t + c)^p with p ± sp. */
  omori: { p: number; c: number; k: number; sp: number | null; n: number; t_days: number; note?: string } | null;
  t_hours: number[];
}

export interface NewsZone {
  zone: string;
  n: number;
  largest: number;
}

export interface NewsReport {
  month: string;
  generated_at: string;
  overview: {
    events: number;
    zone?: number; // inside a monitored fault zone
    outside?: number; // outside every zone
    significant: number;
    sources: string[];
  };
  largest: { world: Quake | null; zone: Quake | null };
  sequences: NewsSequence[];
  zones: NewsZone[];
  notable: Quake[];
}

/** data/news/index.json, from the prerender payload where there is one. */
export const useNewsIndex = () => usePublicData<NewsIndex>("news-index", "news/index.json");

/** data/news/YYYY-MM.json for one monthly report. */
export const useNewsMonth = (month: string) =>
  usePublicData<NewsReport>(`news-${month}`, `news/${month}.json`);
