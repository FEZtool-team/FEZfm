<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header>
      <h1 class="text-3xl font-bold text-fez-50 sm:text-4xl">Archive</h1>
      <p class="paragraph mt-2 max-w-2xl text-sm">
        Every merged event the monitor has stored, one calendar month (UTC) at a time, back to 1990. Each month is
        also available as CSV and JSON. History is worldwide M4.5 and above (the catalogue's uniform completeness),
        while the Iran region holds every magnitude the sources report; recent months also hold smaller worldwide
        events.
      </p>
    </header>

    <div class="mt-5 flex flex-wrap items-center gap-2 text-sm">
      <label class="sr-only" for="month">Month</label>
      <select id="month" v-model="month" class="field w-auto rounded-full py-1.5 pr-8" :disabled="!months.length">
        <option v-for="m in months" :key="m.month" :value="m.month">{{ monthLabel(m.month) }} ({{ m.events }})</option>
      </select>
      <QuakeFilters more hide-window :events="events" class="contents" />
      <a
        v-if="month"
        :href="`${base}data/archive/${month}.csv`"
        download
        class="rounded-full border border-glass-strong px-3 py-1.5 text-xs text-fez-100 transition-colors hover:border-fez-400 hover:text-fez-50"
      >Download CSV</a>
      <a
        v-if="month"
        :href="`${base}data/archive/${month}.json`"
        download
        class="rounded-full border border-glass-strong px-3 py-1.5 text-xs text-fez-100 transition-colors hover:border-fez-400 hover:text-fez-50"
      >Download JSON</a>
    </div>

    <p class="mt-3 text-xs text-fez-400">
      <template v-if="error">The archive could not be loaded ({{ error }}).</template>
      <template v-else-if="!months.length">No archived months yet.</template>
      <template v-else-if="loading || !month">Loading {{ monthLabel(month || months[0].month) }}…</template>
      <template v-else-if="fullMode">{{ shownEvents.length }} of {{ events.length }} events in {{ monthLabel(month) }} match these filters.</template>
      <template v-else>
        {{ fmt(monthInfo?.events ?? 0) }} events in {{ monthLabel(month) }}; each number is the count in that
        area<template v-if="lightEvents.length">, {{ lightEvents.length }} loaded in view</template>. Zoom in to load
        individual events.
      </template>
    </p>

    <ClientOnly>
      <QuakeMap
        class="mt-4 h-[420px] lg:h-[520px]"
        :events="mapEvents"
        :heat="fullMode ? null : grid"
        :selected="selected"
        @select="select"
        @view="onView"
      />
      <template #fallback>
        <div class="mt-4 h-[420px] rounded-lg border border-glass bg-fez-950 lg:h-[520px]" />
      </template>
    </ClientOnly>

    <section v-if="fullMode" class="mt-6" aria-labelledby="archive-list">
      <h2 id="archive-list" class="text-lg font-semibold text-fez-100">Events</h2>
      <div class="mt-3 overflow-x-auto rounded-lg border border-glass">
        <table class="w-full text-left text-sm">
          <thead class="border-b border-glass text-xs text-fez-400">
            <tr>
              <th class="px-4 py-2.5 font-normal">Time (UTC)</th>
              <th class="px-4 py-2.5 text-right font-normal">Mag</th>
              <th class="px-4 py-2.5 text-right font-normal">Depth</th>
              <th class="px-4 py-2.5 font-normal">Place</th>
              <th class="hidden px-4 py-2.5 font-normal md:table-cell">Sources</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="q in rows"
              :key="q.id"
              class="cursor-pointer border-b border-glass transition-colors last:border-0 hover:bg-fez-800/50"
              :class="selected === q.id ? 'bg-fez-800/70' : ''"
              :aria-current="selected === q.id ? 'true' : undefined"
              tabindex="0"
              @click="select(q.id, true)"
              @keydown.enter="select(q.id, true)"
            >
              <td class="whitespace-nowrap px-4 py-2.5 tabular-nums text-fez-300">{{ q.t.slice(0, 16).replace("T", " ") }}</td>
              <td class="px-4 py-2.5 text-right tabular-nums" :class="q.sig ? 'font-medium text-fm-300' : 'text-fez-100'">
                {{ q.mag != null ? q.mag.toFixed(1) : "–" }}
              </td>
              <td class="whitespace-nowrap px-4 py-2.5 text-right tabular-nums text-fez-300">{{ q.depth != null ? `${q.depth.toFixed(0)} km` : "–" }}</td>
              <td class="px-4 py-2.5 text-fez-100">
                {{ q.place || "Unnamed location" }}
                <span v-if="q.zone" class="ml-1 text-xs text-fm-300">{{ zoneLabel(q.zone) }} zone</span>
              </td>
              <td class="hidden px-4 py-2.5 text-xs text-fez-400 md:table-cell">
                {{ q.sources.map((s) => SOURCE_LABELS[s.name] ?? s.name).join(", ") }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!loading && month && !shownEvents.length" class="px-5 py-10 text-center text-sm text-fez-400">
          No events match these filters in {{ monthLabel(month) }}.
        </p>
        <div v-if="shownEvents.length > limit" class="border-t border-glass p-4 text-center">
          <BaseButton variant="ghost" @click="limit += STEP">Show more ({{ shownEvents.length - limit }} left)</BaseButton>
        </div>
      </div>
    </section>

    <section v-else-if="month" class="mt-6 rounded-lg border border-glass p-5 text-center">
      <p class="paragraph mx-auto max-w-xl text-sm">
        The map opens with per-area event counts so opening a month stays fast, and loads the events you zoom in on.
        To search, filter and list all {{ fmt(monthInfo?.events ?? 0) }} events of {{ monthLabel(month) }}, load the full
        list.
      </p>
      <BaseButton class="mt-3" @click="enterFull">List all {{ fmt(monthInfo?.events ?? 0) }} events</BaseButton>
    </section>

    <section class="mt-10" aria-labelledby="archive-months">
      <h2 id="archive-months" class="text-lg font-semibold text-fez-100">Monthly summaries</h2>
      <p class="paragraph mt-1 text-sm">The largest events, significant events and events in the monitored fault zones for each month.</p>
      <ul class="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <li v-for="m in months" :key="m.month">
          <NuxtLink
            :to="`/archive/${m.month}/`"
            class="block rounded-lg border border-glass p-4 transition-colors hover:border-glass-strong hover:bg-fez-800/50"
          >
            <span class="font-medium text-fez-50">Earthquakes in {{ monthLabel(m.month) }}</span>
            <span class="mt-1 block text-xs tabular-nums text-fez-400">
              {{ m.events.toLocaleString("en-GB") }} events, {{ (m.zone ?? 0).toLocaleString("en-GB") }} in a monitored zone,
              {{ m.significant.toLocaleString("en-GB") }} significant
            </span>
          </NuxtLink>
        </li>
      </ul>
    </section>
  </div>
</template>

<script setup lang="ts">
import type { Quake } from "~/composables/useQuakes";
import { CELL_Z, chunkOf, toQuake } from "~/composables/useArchive";
import type { CellChunk, GridData, LightQuake } from "~/composables/useArchive";
import { organization, ORGANIZATION_ID } from "~/data/schema";

const STEP = 100;
const base = useRuntimeConfig().app.baseURL;
const route = useRoute();
const { matches, isFiltered } = useQuakes();

// The month list is prerendered, so the month links are in the HTML.
const { data: index } = await useArchiveIndex();
const months = computed(() => index.value?.months ?? []);
const month = ref("");
// Overview mode: a density grid plus events loaded cell by cell as the map is
// zoomed and panned. Full mode: the whole month, as before, for filters and
// the event table.
const fullMode = ref(false);
const events = ref<Quake[]>([]);
const grid = ref<GridData | null>(null);
const viewZoom = ref(0);
const loaded = ref(new Map<string, { e: LightQuake; cell: number }>());
const fetchedChunks = ref(new Set<number>());
const loading = ref(false);
const error = ref<string | null>(null);
const selected = ref<string | null>(null);
const limit = ref(STEP);

const monthInfo = computed(() => months.value.find((m) => m.month === month.value));
const lightEvents = computed(() => [...loaded.value.values()].map(({ e }) => toQuake(e)));
const shownEvents = computed(() => events.value.filter(matches));
const mapEvents = computed(() => (fullMode.value ? shownEvents.value : viewZoom.value >= CELL_Z ? lightEvents.value : []));
const rows = computed(() => shownEvents.value.slice(0, limit.value));
watch(shownEvents, () => (limit.value = STEP));

const getJson = async (path: string) => {
  const r = await fetch(`${base}data/archive/${path}?t=${Math.floor(Date.now() / 60e3)}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
};

watch(month, async (m) => {
  if (!m) return;
  loading.value = true;
  selected.value = null;
  fullMode.value = false;
  events.value = [];
  grid.value = null;
  viewZoom.value = 0;
  loaded.value = new Map();
  fetchedChunks.value = new Set();
  try {
    grid.value = await getJson(`${m}.grid.json`);
    error.value = null;
  } catch (e) {
    grid.value = null;
    error.value = e instanceof Error ? e.message : String(e);
  } finally {
    loading.value = false;
  }
});

// Filters need the whole month to be exact; loading it once they are used
// keeps every existing filter behaviour identical.
watch(
  () => isFiltered(false),
  (on) => {
    if (on) void enterFull();
  }
);

const enterFull = async () => {
  if (!month.value || fullMode.value) return;
  loading.value = true;
  error.value = null;
  try {
    events.value = (await getJson(`${month.value}.json`)).events;
    fullMode.value = true;
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e);
  } finally {
    loading.value = false;
  }
};

const fetchChunk = async (m: string, c: number) => {
  try {
    const r = await fetch(`${base}data/archive/cells/${m}-${c}.json?t=${Math.floor(Date.now() / 60e3)}`);
    if (!r.ok) return; // no file for this chunk: its cells are empty
    const d: CellChunk = await r.json();
    if (m !== month.value) return;
    for (const [x, y, evs] of d.cells) {
      const cell = y * 2 ** CELL_Z + x;
      for (const e of evs) loaded.value.set(e.id, { e, cell });
    }
  } catch {
    fetchedChunks.value.delete(c); // retry on the next move
  }
};

/** At zoom 8+ load the chunk files whose cells intersect the view. */
const onView = ({ zoom, bounds }: { zoom: number; bounds: { getWest: () => number; getEast: () => number; getNorth: () => number; getSouth: () => number } }) => {
  viewZoom.value = zoom;
  if (fullMode.value || zoom < CELL_Z || !month.value) return;
  const nx = 2 ** CELL_Z;
  const ny = 2 ** (CELL_Z - 1);
  const wrap = (lon: number) => ((lon % 360) + 360) % 360;
  const x0 = Math.min(nx - 1, Math.max(0, Math.floor((wrap(bounds.getWest()) / 360) * nx)));
  const x1 = Math.min(nx - 1, Math.max(0, Math.floor((wrap(bounds.getEast()) / 360) * nx)));
  const y0 = Math.min(ny - 1, Math.max(0, Math.floor(((90 - bounds.getNorth()) / 180) * ny)));
  const y1 = Math.min(ny - 1, Math.max(0, Math.floor(((90 - bounds.getSouth()) / 180) * ny)));
  // Only keep events the view can show; the chunk files stay cached, so
  // panning back is instant.
  const visible = new Set<number>();
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) visible.add(y * nx + x);
  for (const [id, rec] of loaded.value) if (!visible.has(rec.cell)) loaded.value.delete(id);
  for (let y = y0; y <= y1; y++) {
    for (let c = chunkOf(x0, y); c <= chunkOf(x1, y); c++) {
      if (!fetchedChunks.value.has(c)) {
        fetchedChunks.value.add(c);
        void fetchChunk(month.value, c);
      }
    }
  }
};

onMounted(() => {
  if (!index.value) {
    error.value = "no archive index";
    return;
  }
  // ?month=YYYY-MM opens that month (links from the month pages).
  const asked = String(route.query.month ?? "");
  month.value = months.value.some((m) => m.month === asked) ? asked : (months.value[0]?.month ?? "");
});

const select = (id: string, fromList = false) => {
  selected.value = id;
  if (fromList || !fullMode.value) return;
  // A quake picked on the map may be past the end of the list.
  const i = shownEvents.value.findIndex((q) => q.id === id);
  if (i >= limit.value) limit.value = Math.ceil((i + 1) / STEP) * STEP;
  nextTick(() => document.querySelector('tr[aria-current="true"]')?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
};

const fmt = (n: number) => n.toLocaleString("en-GB");

const site = useRuntimeConfig().public.siteUrl;
usePageSeo({
  path: "/archive/",
  title: "Earthquake archive by month, worldwide | FEZfm",
  description:
    "Every earthquake FEZfm has stored, one calendar month (UTC) at a time: a map, filters, monthly summaries and CSV and JSON downloads for the whole world.",
});
useJsonLd(() => [
  organization,
  {
    "@type": "DataCatalog",
    "@id": `${site}/archive/#catalog`,
    name: "FEZfm earthquake archive",
    description: "Every merged earthquake FEZfm has stored, one dataset per calendar month (UTC).",
    url: `${site}/archive/`,
    publisher: { "@id": ORGANIZATION_ID },
    dataset: months.value.map((m) => ({ "@id": `${site}/archive/${m.month}/#dataset` })),
  },
]);
</script>
