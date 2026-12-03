<template>
  <div class="flex flex-wrap items-center gap-2 text-sm">
    <div v-if="!hideWindow" class="flex rounded-full border border-glass p-1" role="group" aria-label="Time window">
      <button
        v-for="(w, key) in WINDOWS"
        :key="key"
        type="button"
        class="rounded-full px-3 py-1 transition-colors"
        :class="win === key ? 'bg-fez-50 text-fez-900' : 'text-fez-300 hover:text-fez-50'"
        :aria-pressed="win === key"
        @click="win = key"
      >
        {{ key }}
      </button>
    </div>

    <div class="relative">
      <button
        type="button"
        class="field flex w-auto items-center gap-1.5 rounded-full py-1.5 pl-3 pr-2.5"
        :aria-expanded="open"
        aria-haspopup="listbox"
        @click="open = !open"
      >
        <span>{{ countryLabel }}</span>
        <svg
          class="h-3.5 w-3.5 opacity-60"
          :class="open ? 'rotate-180' : ''"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          aria-hidden="true"
        >
          <path d="M4 6l4 4 4-4" />
        </svg>
      </button>
      <div v-if="open" class="fixed inset-0 z-30" aria-hidden="true" @click="open = false" />
      <div
        v-if="open"
        class="absolute left-0 top-full z-40 mt-1.5 max-h-80 w-60 overflow-y-auto rounded-lg border border-glass bg-fez-900 p-2 shadow-lg shadow-black/40"
      >
        <p class="px-2 pb-1 pt-0.5 text-xs text-fez-400">
          {{ countries.length ? `${countries.length} selected` : "No selection: all countries shown" }}
        </p>
        <label
          v-for="c in countryList"
          :key="c.value"
          class="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 hover:bg-fez-800/60"
        >
          <input v-model="countries" type="checkbox" :value="c.value" class="accent-fez-400" />
          <span class="flex-1 truncate">{{ c.label }}</span>
          <span class="text-xs tabular-nums text-fez-400">{{ c.n }}</span>
        </label>
        <button
          v-if="countries.length"
          type="button"
          class="mt-1 w-full rounded-md px-2 py-1.5 text-left text-sm text-fez-300 hover:bg-fez-800/60"
          @click="countries = []"
        >
          Clear selection
        </button>
      </div>
    </div>

    <label class="sr-only" :for="`${uid}-minmag`">Minimum magnitude</label>
    <select :id="`${uid}-minmag`" v-model.number="minMag" class="field w-auto rounded-full py-1.5 pr-8">
      <option v-for="m in [0, 2.5, 3, 4, 5, 6]" :key="m" :value="m">{{ m === 0 ? "Any magnitude" : `M${m}+` }}</option>
    </select>

    <template v-if="more">
      <label class="sr-only" :for="`${uid}-depth`">Depth</label>
      <select :id="`${uid}-depth`" v-model="depth" class="field w-auto rounded-full py-1.5 pr-8">
        <option v-for="(d, key) in DEPTHS" :key="key" :value="key">{{ d.label }}</option>
      </select>

      <label class="sr-only" :for="`${uid}-flag`">Event type</label>
      <select :id="`${uid}-flag`" v-model="flag" class="field w-auto rounded-full py-1.5 pr-8">
        <option v-for="(label, key) in FLAGS" :key="key" :value="key">{{ label }}</option>
      </select>

      <label class="sr-only" :for="`${uid}-source`">Reported by</label>
      <select :id="`${uid}-source`" v-model="source" class="field w-auto rounded-full py-1.5 pr-8">
        <option value="all">Any source</option>
        <option v-for="(label, key) in SOURCE_LABELS" :key="key" :value="key">Reported by {{ label }}</option>
      </select>
    </template>

    <button
      v-if="filtered"
      type="button"
      class="flex items-center gap-1 rounded-full border border-glass-strong px-3 py-1 text-xs text-fez-200 transition-colors hover:border-fez-400 hover:text-fez-50"
      title="Reset every filter to its default"
      @click="reset()"
    >
      <CloseIcon class="text-sm" aria-hidden="true" />
      Clear
    </button>

    <template v-if="exportable">
      <button
        type="button"
        class="rounded-full border border-glass-strong px-3 py-1 text-xs text-fez-200 transition-colors hover:border-fez-400 hover:text-fez-50"
        :title="`Download the ${shown.length} events matching the current filters`"
        @click="exportView('csv')"
      >Export CSV</button>
      <button
        type="button"
        class="rounded-full border border-glass-strong px-3 py-1 text-xs text-fez-200 transition-colors hover:border-fez-400 hover:text-fez-50"
        :title="`Download the ${shown.length} events matching the current filters`"
        @click="exportView('json')"
      >Export JSON</button>
    </template>
  </div>
</template>

<script setup lang="ts">
import CloseIcon from "~icons/material-symbols-light/close-rounded";
import type { Quake } from "~/composables/useQuakes";

// `more` adds depth, event type and source; `hideWindow` is for pages with their own time range;
// `exportable` adds the CSV/JSON buttons for the filtered view.
// `events` lists the countries to offer (default: the loaded feed in the current time window).
const props = withDefaults(
  defineProps<{ more?: boolean; hideWindow?: boolean; exportable?: boolean; events?: Quake[] }>(),
  { more: false, hideWindow: false, exportable: false, events: undefined }
);
const { latest, now, win, countries, minMag, depth, flag, source, isFiltered, reset } = useQuakes();
const allFiltered = useQuakes().filtered;
// Rows the export writes: the page's own list, or the feed under the current filters.
const shown = computed(() => props.events ?? allFiltered.value);
const filtered = computed(() => isFiltered(!props.hideWindow));

const exportView = (format: "csv" | "json") => {
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
  const rows = shown.value;
  if (format === "csv") downloadText(eventsToCsv(rows), `fezfm_events_${stamp}.csv`, "text/csv;charset=utf-8");
  else downloadText(eventsToJson(rows), `fezfm_events_${stamp}.json`, "application/json");
};
const open = ref(false);
const countryLabel = computed(() => {
  if (countries.value.length === 0) return "All countries";
  if (countries.value.length === 1) {
    const c = countries.value[0];
    return c === OPEN_OCEAN ? "Open ocean" : c;
  }
  return `${countries.value.length} countries`;
});
const countryList = computed(() => {
  // Counts follow the time window, so they match the list.
  const since = now.value - WINDOWS[win.value].ms;
  const pool = props.events ?? (latest.value?.events ?? []).filter((q) => Date.parse(q.t) >= since);
  const opts = countryOptions(pool);
  // Keep the current choices listed even when the new data has none of them.
  for (const value of countries.value) {
    if (!opts.some((c) => c.value === value)) {
      opts.push({ value, n: 0, label: value === OPEN_OCEAN ? "Open ocean" : value });
    }
  }
  return opts;
});
const uid = useId();
</script>
