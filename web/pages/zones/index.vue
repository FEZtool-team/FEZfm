<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header class="flex items-center gap-3">
      <ToolsToolBadge />
      <h1 class="text-3xl font-bold text-fez-50 sm:text-4xl">Fault zones</h1>
    </header>
    <p class="paragraph mt-3 max-w-3xl text-sm">
      The 21 core fault zones FEZfm monitors in the Middle East, plus published traces of the other regional systems
      covered by this site, grouped into four regions. Each zone has a profile page with a plan map, a time section and
      a depth section: the stored events are projected onto the zone's trace, so a point's position along the trace is
      its distance in km from the start.
    </p>

    <dl v-if="zones" class="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
      <div v-for="s in overview" :key="s.label" class="rounded-lg border border-glass p-4">
        <dt class="text-xs text-fez-400">{{ s.label }}</dt>
        <dd class="mt-1 text-2xl font-semibold tabular-nums text-fez-50">{{ s.value }}</dd>
      </div>
    </dl>

    <template v-if="zones">
      <section v-for="region in regions" :key="region" class="mt-10" :aria-labelledby="`region-${region}`">
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <h2 :id="`region-${region}`" class="text-xl font-semibold text-fez-50">
            {{ region }}
            <span class="ml-1 text-sm font-normal text-fez-400">{{ regionZones(region).length }} zones</span>
          </h2>
          <p class="text-xs tabular-nums text-fez-400">
            {{ regionEvents(region).toLocaleString("en-GB") }} stored events · largest M{{ regionLargest(region) }}
          </p>
        </div>

        <ZonesRegionMap v-if="regionZones(region).length" :region="region" :zones="zones.zones" class="mt-3" />

        <ul class="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <li v-for="z in regionSorted(region)" :key="z.name">
            <NuxtLink
              :to="`/zones/${z.name}/`"
              class="group block h-full rounded-lg border border-glass p-4 transition-colors hover:border-fm-400"
            >
              <div class="flex items-baseline justify-between gap-2">
                <h3 class="text-base font-semibold text-fez-50 group-hover:text-fm-300">{{ zoneLabel(z.name) }}</h3>
                <span class="text-xs text-fez-400">&rarr;</span>
              </div>
              <p class="mt-2 text-2xl font-light tabular-nums text-fez-50">
                {{ z.n.toLocaleString("en-GB") }}
                <span class="text-sm text-fez-400">events</span>
              </p>
              <p class="mt-1 text-xs tabular-nums text-fez-400">
                <template v-if="z.largest != null">Largest M{{ z.largest.toFixed(1) }} · </template>
                {{ z.length_km.toLocaleString("en-GB", { maximumFractionDigits: 0 }) }} km trace · {{ z.width_km }} km
                half-width<template v-if="z.approximate"> · approximate trace</template>
              </p>
              <p class="mt-1 text-xs tabular-nums text-fez-500">
                <template v-if="z.t_min && z.t_max">{{ z.t_min.slice(0, 10) }} to {{ z.t_max.slice(0, 10) }} · </template>
                {{ z.events.length ? "time and depth sections" : "no stored events yet" }}
              </p>
            </NuxtLink>
          </li>
        </ul>
      </section>
    </template>

    <p v-else-if="error" class="mt-6 text-sm text-fez-400">The zone profiles could not be loaded ({{ error }}).</p>
    <p v-else class="mt-6 text-sm text-fez-400">No zone profiles yet.</p>

    <p class="mt-8 max-w-3xl text-xs text-fez-500">
      Core-zone traces come from published fault locations and are marked approximate until the original KML traces
      are added; buffers are FEZfm's widths. The regional zones are published traces from the GEM Global
      Active Faults database, EDSF13 (SHARE), the Bird (2003) PB2002 plate boundaries and the HKGS 1:100,000
      geological map, buffered for monitoring. Events are the merged USGS, EMSC and ISC
      catalogue (<NuxtLink to="/about" class="underline decoration-fez-600 underline-offset-4 hover:text-fez-50">sources and method</NuxtLink>),
      projected onto the nearest zone trace inside its buffer.
    </p>
  </div>
</template>

<script setup lang="ts">
import { zoneLabel } from "~/composables/useQuakes";
import { breadcrumbs, datasetBase, download, organization } from "~/data/schema";

const { data: zones, error } = await useZones();

const REGION_ORDER = ["East Asia", "Middle East", "Europe", "America"];

const regions = computed(() => {
  const present = new Set(zones.value?.zones.map((z) => z.region) ?? []);
  return [...REGION_ORDER.filter((r) => present.has(r)), ...[...present].filter((r) => !REGION_ORDER.includes(r)).sort()];
});

const regionZones = (region: string) => (zones.value?.zones ?? []).filter((z) => z.region === region);
const regionSorted = (region: string) => [...regionZones(region)].sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
const regionEvents = (region: string) => regionZones(region).reduce((sum, z) => sum + z.n, 0);
const regionLargest = (region: string) => {
  const best = regionZones(region).reduce<number | null>(
    (m, z) => (z.largest != null && (m == null || z.largest > m) ? z.largest : m),
    null
  );
  return best != null ? best.toFixed(1) : "–";
};

const overview = computed(() => {
  const zs = zones.value?.zones ?? [];
  const n = zs.reduce((sum, z) => sum + z.n, 0);
  const withEvents = zs.filter((z) => z.n > 0).length;
  const largest = zs.reduce<number | null>((best, z) => (z.largest != null && (best == null || z.largest > best) ? z.largest : best), null);
  return [
    { label: "Monitored zones", value: String(zs.length) },
    { label: "Zone events stored", value: n.toLocaleString("en-GB") },
    { label: "Zones with events", value: String(withEvents) },
    { label: "Largest zone event", value: largest != null ? `M${largest.toFixed(1)}` : "–" },
  ];
});

const site = useRuntimeConfig().public.siteUrl;
usePageSeo({
  path: "/zones/",
  title: "Fault-zone seismicity profiles: plan maps, time and depth sections | FEZfm",
  description:
    "40 monitored fault zones across East Asia, the Middle East, Europe and America, each with a plan map and time and depth sections built from the merged USGS, EMSC and ISC earthquake catalogue.",
});
useJsonLd(() => [
  organization,
  {
    "@type": "Dataset",
    "@id": `${site}/zones/#dataset`,
    name: "FEZfm fault-zone seismicity profiles",
    description:
      "Events of the merged earthquake catalogue projected onto the monitored fault-zone traces of four regions, with the distance along each trace, for plan maps and time and depth sections.",
    url: `${site}/zones/`,
    ...(zones.value ? { dateModified: zones.value.generated_at } : {}),
    ...datasetBase(),
    distribution: [download(`${site}/data/zones.json`, "All zone profiles, JSON")],
  },
  breadcrumbs(site, [
    { name: "FEZfm", path: "/" },
    { name: "Fault zones", path: "/zones/" },
  ]),
]);
</script>
