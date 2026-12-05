import type { Quake, QuakeCmt } from "~/composables/useQuakes";

export interface MonthInfo {
  month: string; // YYYY-MM, UTC
  events: number;
  /** Events inside a monitored fault zone (absent in exports made before this field existed). */
  zone?: number;
  significant: number;
}

export interface ArchiveIndex {
  generated_at: string;
  months: MonthInfo[]; // newest first
}

/** Month pages with fewer events (a partly collected first month) get noindex and stay out of the sitemap. */
export const MIN_INDEXED_EVENTS = 100;

/** The most rows the month page lists; the CSV has every event. */
export const MONTH_ROW_LIMIT = 500;

export const isMonth = (m: string) => /^\d{4}-(0[1-9]|1[0-2])$/.test(m);

/** The archive map loads a month by viewport, so the first fetch is tiny. */
export const CELL_Z = 8;
export const CHUNK_CELLS = 32;
export const CHUNKS_PER_BAND = 2 ** CELL_Z / CHUNK_CELLS;

/** Chunk file index for a cell, matching the exporter (collector/fezfm/export.py). */
export const chunkOf = (x: number, y: number) => y * CHUNKS_PER_BAND + Math.floor(x / CHUNK_CELLS);

/** Heatmap counts per cell, one grid per zoom level (levels 2-7). */
export interface GridData {
  month: string;
  levels: Record<string, number[][]>; // rows of counts, row-major lon bins
}

/** An archive-map event: everything the popup needs, without country or source URLs. */
export interface LightQuake {
  id: string;
  t: string;
  lat: number;
  lon: number;
  depth: number | null;
  mag: number | null;
  magType: string | null;
  place: string | null;
  headline: string;
  src: string;
  sources: { name: string }[];
  region: boolean;
  zone: string | null;
  zoneKm: number | null;
  sig: boolean;
  sequence: boolean;
  cmt?: QuakeCmt;
  wf?: string;
}

/** One chunk file: up to 32 cells of light events. */
export interface CellChunk {
  month: string;
  z: number;
  cells: [number, number, LightQuake[]][];
}

/** Pad a light record to the full Quake shape the map and popups expect. */
export const toQuake = (l: LightQuake): Quake => ({
  ...l,
  country: null,
  sources: l.sources.map((s) => ({ name: s.name, url: null })),
});

/** data/archive/index.json, from the prerender payload where there is one. */
export const useArchiveIndex = () => usePublicData<ArchiveIndex>("archive-index", "archive/index.json");

/** "October 2026" */
export const monthLabel = (m: string) =>
  m ? new Date(`${m}-01T00:00:00Z`).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }) : "";

/** "2026-10-01/2026-10-31" */
export const monthInterval = (m: string) => {
  const [y, mo] = m.split("-").map(Number);
  const last = new Date(Date.UTC(y, mo, 0)).getUTCDate();
  return `${m}-01/${m}-${String(last).padStart(2, "0")}`;
};

export type MonthRow = Pick<Quake, "id" | "t" | "mag" | "magType" | "depth" | "place" | "region" | "sig" | "sequence" | "zone"> & {
  sources: string[];
};

export interface MonthSummary {
  month: string;
  events: number;
  zone: number;
  significant: number;
  /** Source names that reported at least one event this month. */
  sources: string[];
  largest: MonthRow | null;
  largestZone: MonthRow | null;
  /** Significant events and events in a monitored fault zone, newest first. */
  rows: MonthRow[];
  rowsTotal: number;
}

const row = (q: Quake): MonthRow => ({
  id: q.id,
  t: q.t,
  mag: q.mag,
  magType: q.magType,
  depth: q.depth,
  place: q.place,
  region: q.region,
  sig: q.sig,
  sequence: q.sequence,
  zone: q.zone,
  sources: q.sources.map((s) => s.name),
});

const largestOf = (list: Quake[]) =>
  list.reduce<Quake | null>((a, q) => (q.mag != null && q.mag > (a?.mag ?? -Infinity) ? q : a), null);

/** What the month page shows, computed from data/archive/YYYY-MM.json (events newest first). */
export const summarizeMonth = (month: string, events: Quake[]): MonthSummary => {
  const zoned = events.filter((q) => q.zone);
  const listed = events.filter((q) => q.sig || q.zone);
  const largest = largestOf(events);
  const largestZone = largestOf(zoned);
  return {
    month,
    events: events.length,
    zone: zoned.length,
    significant: events.filter((q) => q.sig).length,
    sources: [...new Set(events.flatMap((q) => q.sources.map((s) => s.name)))],
    largest: largest && row(largest),
    largestZone: largestZone && row(largestZone),
    rows: listed.slice(0, MONTH_ROW_LIMIT).map(row),
    rowsTotal: listed.length,
  };
};
