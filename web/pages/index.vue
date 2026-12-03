<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header class="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div>
        <h1 class="text-3xl font-bold text-fez-50 sm:text-4xl">Recent earthquakes worldwide</h1>
        <p class="paragraph mt-2 max-w-2xl text-sm">
          Reports from USGS, EMSC and ISC, merged into one feed and refreshed every 30 minutes. Fault zones are
          monitored for every event; outside them, M{{ latest?.world_min_mag ?? 2.5 }} and above.
        </p>
      </div>
      <QuakeFilters more exportable />
    </header>

    <QuakeStatus class="mt-5" />
    <QuakeStats class="mt-5" />

    <div class="mt-6 grid gap-6 lg:grid-cols-12">
      <section class="order-2 lg:order-none lg:col-span-6 xl:col-span-5" aria-labelledby="feed-title">
        <h2 id="feed-title" class="sr-only">Event feed</h2>
        <!-- The list scrolls inside its own panel, the same height as the map beside it. -->
        <div
          class="max-h-[70vh] overflow-y-auto overscroll-contain rounded-lg border border-glass lg:h-[calc(100vh-14rem)] lg:max-h-none"
          @scroll.passive="onScroll"
        >
          <template v-if="latest">
            <QuakeCard
              v-for="q in shown"
              :key="q.id"
              :q="q"
              :now="now"
              :selected="selected === q.id"
              @select="select"
            />
            <p v-if="!filtered.length" class="px-5 py-10 text-center text-sm text-fez-400">
              No events match these filters in the {{ WINDOWS[win].label.toLowerCase() }}.
            </p>
            <div v-if="filtered.length > limit" class="p-4 text-center">
              <BaseButton variant="ghost" @click="limit += STEP">Show more ({{ filtered.length - limit }} left)</BaseButton>
            </div>
          </template>
          <div v-else class="space-y-px" aria-hidden="true">
            <div v-for="i in 6" :key="i" class="h-[92px] animate-pulse bg-fez-800/40" />
          </div>
        </div>
      </section>

      <!-- On phones the map comes first, so it is not below a long list. -->
      <aside class="order-1 space-y-6 lg:order-none lg:col-span-6 xl:col-span-7">
        <ClientOnly>
          <QuakeMap class="h-[420px] lg:sticky lg:top-20 lg:h-[calc(100vh-14rem)]" :events="filtered" :selected="selected" @select="select" />
          <template #fallback>
            <div class="h-[420px] rounded-lg border border-glass bg-fez-950 lg:h-[calc(100vh-14rem)]" />
          </template>
        </ClientOnly>
      </aside>
    </div>

    <div class="mt-6 grid gap-6 lg:grid-cols-12">
      <QuakeDaily v-if="latest" class="lg:col-span-6 xl:col-span-5" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { organization, website } from "~/data/schema";

await usePrerenderedLatest();
const { latest, filtered, now, win, countries, minMag, depth, flag, source, selected } = useQuakes();
// Cards are added a page at a time as the panel is scrolled, so a 7-day
// window with thousands of events stays fast.
const STEP = 50;
const limit = ref(STEP);
const shown = computed(() => filtered.value.slice(0, limit.value));
// Reset on a filter change only; `filtered` also updates on every clock tick.
watch([win, countries, minMag, depth, flag, source], () => (limit.value = STEP));

const onScroll = (e: Event) => {
  const el = e.target as HTMLElement;
  if (el.scrollTop + el.clientHeight > el.scrollHeight - 600 && limit.value < filtered.value.length) limit.value += STEP;
};

const select = (id: string) => {
  selected.value = id;
  // A quake picked on the map may be past the end of the short list.
  const i = filtered.value.findIndex((q) => q.id === id);
  if (i >= limit.value) limit.value = Math.ceil((i + 1) / STEP) * STEP;
  // Bring the card into view when the selection comes from the map.
  nextTick(() => document.querySelector('[aria-current="true"]')?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
};

usePageSeo({
  path: "/",
  title: "Recent earthquakes worldwide | FEZfm fault monitoring",
  description:
    "Recent earthquakes worldwide: USGS, EMSC and ISC reports merged every 30 minutes, with a beach-ball map, monitored fault zones and CSV, JSON, GeoJSON and Parquet downloads.",
});
useJsonLd([organization, website(useRuntimeConfig().public.siteUrl)]);
</script>
