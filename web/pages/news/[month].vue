<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header class="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div>
        <NuxtLink to="/news/" class="text-sm text-fez-400 transition-colors hover:text-fez-100">All reports</NuxtLink>
        <h1 class="mt-1 text-3xl font-bold text-fez-50 sm:text-4xl">{{ monthLabel(month) }} report</h1>
        <p v-if="report" class="paragraph mt-2 text-sm">Generated {{ utc(report.generated_at) }}, covering {{ monthInterval(month) }} (UTC).</p>
      </div>
    </header>

    <template v-if="report">
      <dl class="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div v-for="s in summary" :key="s.label" class="rounded-lg border border-glass p-4">
          <dt class="text-xs text-fez-400">{{ s.label }}</dt>
          <dd class="mt-1 text-2xl font-semibold tabular-nums text-fez-50">{{ s.value.toLocaleString("en-GB") }}</dd>
        </div>
      </dl>
      <p class="mt-2 text-xs text-fez-400">
        Reported by {{ report.overview.sources.map((s) => SOURCE_LABELS[s] ?? s).join(", ") }}.
      </p>

      <section class="mt-8" aria-labelledby="largest-title">
        <h2 id="largest-title" class="text-lg font-semibold text-fez-100">Largest events</h2>
        <div class="mt-3 grid gap-3 md:grid-cols-2">
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Worldwide</h3>
            <LargestEvent v-if="report.largest.world" :q="report.largest.world" />
            <p v-else class="mt-2 text-sm text-fez-400">No events outside the monitored fault zones this month.</p>
          </div>
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Inside a monitored fault zone</h3>
            <LargestEvent v-if="report.largest.zone" :q="report.largest.zone" />
            <p v-else class="mt-2 text-sm text-fez-400">No events in a monitored fault zone this month.</p>
          </div>
        </div>
      </section>

      <section v-if="report.sequences.length" class="mt-8" aria-labelledby="sequences-title">
        <h2 id="sequences-title" class="text-lg font-semibold text-fez-100">Active sequences</h2>
        <p class="paragraph mt-1 text-sm">
          Mainshock-aftershock sequences found in the month with the Utsu windows. The Omori fit is
          <BaseMath tex="\lambda(t) = \dfrac{K}{(t + c)^p}" />, with <BaseMath tex="t" /> in days after the mainshock.
        </p>
        <div class="mt-3 grid gap-3 lg:grid-cols-2">
          <div v-for="s in report.sequences" :key="s.id" class="rounded-lg border border-glass p-4">
            <p class="font-medium text-fez-50">M{{ s.mag.toFixed(1) }} earthquake, {{ s.place || "unnamed location" }}</p>
            <p class="mt-1 text-xs tabular-nums text-fez-400">
              {{ utc(s.t) }} · {{ s.n }} aftershocks within {{ s.r_km }} km over {{ s.t_days }} days, M{{ s.floor }} and above
            </p>
            <p v-if="s.omori" class="mt-2 text-sm tabular-nums text-fez-100">
              Omori: p = {{ s.omori.p }} ± {{ s.omori.sp }}, c = {{ s.omori.c }} d, K = {{ s.omori.k }} events/day
            </p>
            <p v-if="s.omori?.note" class="mt-1 text-xs text-fm-300">{{ s.omori.note }}</p>
            <p v-else class="mt-2 text-sm text-fez-400">Too few aftershocks for a stable Omori fit.</p>
          </div>
        </div>
      </section>

      <section v-if="report.zones.length" class="mt-8" aria-labelledby="zones-title">
        <h2 id="zones-title" class="text-lg font-semibold text-fez-100">Monitored fault zones</h2>
        <div class="mt-3 overflow-x-auto rounded-lg border border-glass">
          <table class="w-full text-left text-sm">
            <thead class="border-b border-glass text-xs text-fez-400">
              <tr>
                <th class="px-4 py-2.5 font-normal">Zone</th>
                <th class="px-4 py-2.5 text-right font-normal">Events</th>
                <th class="px-4 py-2.5 text-right font-normal">Largest</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="z in report.zones" :key="z.zone" class="border-b border-glass last:border-0">
                <td class="px-4 py-2.5 text-fez-100">{{ zoneLabel(z.zone) }}</td>
                <td class="px-4 py-2.5 text-right tabular-nums text-fez-300">{{ z.n }}</td>
                <td class="px-4 py-2.5 text-right tabular-nums text-fez-300">M{{ z.largest.toFixed(1) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="mt-8" aria-labelledby="notable-title">
        <h2 id="notable-title" class="text-lg font-semibold text-fez-100">Notable events</h2>
        <p class="paragraph mt-1 text-sm">Significant events of the month, newest first.</p>
        <div class="mt-3 overflow-x-auto rounded-lg border border-glass">
          <table v-if="report.notable.length" class="w-full text-left text-sm">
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
              <tr v-for="q in report.notable" :key="q.id" class="border-b border-glass last:border-0">
                <td class="whitespace-nowrap px-4 py-2.5 tabular-nums text-fez-300">{{ q.t.slice(0, 16).replace("T", " ") }}</td>
                <td class="px-4 py-2.5 text-right font-medium tabular-nums text-fm-300">{{ q.mag?.toFixed(1) ?? "–" }}</td>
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
          <p v-else class="px-5 py-10 text-center text-sm text-fez-400">No significant events this month.</p>
        </div>
      </section>
    </template>

    <p v-else-if="error" class="mt-6 text-sm text-fez-400">
      The {{ monthLabel(month) }} report could not be loaded ({{ error }}).
    </p>
    <p v-else class="mt-6 text-sm text-fez-400">There is no report for {{ monthLabel(month) }} yet.</p>
  </div>
</template>

<script setup lang="ts">
import { isMonth, MIN_INDEXED_EVENTS, monthInterval, monthLabel } from "~/composables/useArchive";
import type { Quake } from "~/composables/useQuakes";
import { organization } from "~/data/schema";

const route = useRoute();
const month = String(route.params.month ?? "");
const valid = isMonth(month);
const site = useRuntimeConfig().public.siteUrl;
const { data: report, error } = valid ? await useNewsMonth(month) : { data: ref(null), error: ref(null) };

const summary = computed(() => {
  const o = report.value?.overview;
  if (!o) return [];
  return [
    { label: "Events", value: o.events },
    { label: "In a monitored zone", value: o.zone ?? 0 },
    { label: "Outside the zones", value: o.outside ?? 0 },
    { label: "Significant", value: o.significant },
  ];
});

// Months whose reports are still thin get noindex, matching the archive pages.
usePageSeo({
  path: `/news/${month}/`,
  title: `${monthLabel(month)} earthquake report | FEZfm`,
  description: `FEZfm monthly report for ${monthLabel(month)}: largest events worldwide and in the monitored fault zones, active sequences and fault-zone activity.`,
  noindex: !report.value || (report.value.overview.events ?? 0) < MIN_INDEXED_EVENTS,
});
useJsonLd(() => {
  const items: Record<string, unknown>[] = [organization];
  if (report.value) {
    items.push({
      "@type": "Report",
      "@id": `${site}/news/${month}/#report`,
      name: `FEZfm earthquake report for ${monthLabel(month)}`,
      datePublished: report.value.generated_at,
      about: "Earthquake activity in the monitored fault zones and significant events worldwide.",
    });
  }
  return items;
});
</script>
