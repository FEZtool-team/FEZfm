<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <template v-if="zone">
      <nav aria-label="Breadcrumb" class="text-xs text-fez-400">
        <NuxtLink to="/zones" class="hover:text-fez-50">Fault zones</NuxtLink>
        <span class="mx-1.5" aria-hidden="true">/</span>
        <span aria-current="page">{{ zoneLabel(zone.name) }}</span>
      </nav>
      <h1 class="mt-3 text-3xl font-bold text-fez-50 sm:text-4xl">{{ zoneLabel(zone.name) }} fault zone</h1>
    <p class="paragraph mt-3 max-w-3xl text-sm">
      {{ zone.n.toLocaleString("en-GB") }} stored events inside the {{ zone.width_km }} km buffer, projected onto the
      zone trace<template v-if="zone.approximate"> (approximate trace)</template>.
      Each point's position along the trace is its distance in km from the start of the trace.
    </p>
    <p v-if="zone.source" class="mt-2 max-w-3xl text-xs text-fez-500">
      Trace: {{ zone.source }}.
    </p>
    <p class="mt-2 max-w-3xl text-xs text-fez-500">
      Zone history reaches back to 1990: worldwide events are stored at M4.5 and above, and Iran-region events at
      every magnitude the sources report. Smaller worldwide events appear only in recent months.
    </p>

    <dl class="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-5">
      <div v-for="s in stats" :key="s.label" class="rounded-lg border border-glass p-4">
        <dt class="text-xs text-fez-400">{{ s.label }}</dt>
        <dd class="mt-1 truncate text-xl font-semibold tabular-nums text-fez-50" :title="s.note">{{ s.value }}</dd>
        <dd v-if="s.note" class="mt-0.5 truncate text-xs text-fez-500">{{ s.note }}</dd>
      </div>
    </dl>

    <div class="mt-5 flex flex-wrap items-center gap-2 text-sm">
      <a
        :href="`${base}data/zones/${zone.name}.csv`"
        download
        class="rounded-full border border-glass-strong px-3 py-1.5 text-xs text-fez-100 transition-colors hover:border-fez-400 hover:text-fez-50"
      >Download CSV</a>
    </div>

    <section class="mt-10" aria-labelledby="plan-title">
      <h2 id="plan-title" class="text-lg font-semibold text-fez-100">Plan map</h2>
      <p class="paragraph mt-1 text-sm">
        The zone trace and its stored events on the site's own GEBCO relief, without a tile service. Markers are sized
        by magnitude and coloured by depth, as on the main map.
      </p>
      <ZonesZoneMap v-if="zone.events.length" :zone="zone" class="mt-3" />
      <p v-else class="mt-3 rounded-lg border border-glass p-5 text-sm text-fez-400">
        No stored events in this zone yet, so there is no map to draw.
      </p>
    </section>

    <section class="mt-10" aria-labelledby="sections-title">
      <h2 id="sections-title" class="text-lg font-semibold text-fez-100">Cross-sections</h2>
      <p class="paragraph mt-1 text-sm">
        Sections along the zone: time against distance along the trace, and depth against distance
        along the trace. Segment kinks of the trace are the dashed horizontal lines.
      </p>
      <div v-if="zone.events.length" class="mt-3 grid gap-3 xl:grid-cols-2">
        <div class="rounded-lg border border-glass p-4">
          <h3 class="text-sm text-fez-400">Time section, {{ zone.t_min?.slice(0, 10) }} to {{ zone.t_max?.slice(0, 10) }}</h3>
          <ZonesSectionChart
            class="mt-2"
            mode="time"
            :events="zone.events"
            :length-km="zone.length_km"
            :seg-km="zone.seg_km"
            :zone-name="zone.name"
            :t-min="zone.t_min"
            :t-max="zone.t_max"
            :d-max="zone.d_max"
          />
          <p class="paragraph mt-2 text-xs">
            Each dot is one event, at its distance along the trace. Time runs left to right; the dot colour is depth
            and the size is magnitude. Migration of activity along the system shows up as diagonal trends.
          </p>
        </div>
        <div class="rounded-lg border border-glass p-4">
          <h3 class="text-sm text-fez-400">Depth section</h3>
          <ZonesSectionChart
            class="mt-2"
            mode="depth"
            :events="zone.events"
            :length-km="zone.length_km"
            :seg-km="zone.seg_km"
            :zone-name="zone.name"
            :d-max="zone.d_max"
          />
          <p class="paragraph mt-2 text-xs">
            Hypocentres against distance along the trace, the section used to read off the seismogenic depth range and
            any dip of the fault along strike.
          </p>
        </div>
      </div>
      <p v-else class="mt-3 rounded-lg border border-glass p-5 text-sm text-fez-400">
        No stored events in this zone yet: the sections appear once the zone has events.
      </p>
    </section>

    <p class="mt-8 text-xs text-fez-500">
      Events are the merged USGS, EMSC and ISC catalogue, kept from the start of collection. Depths and magnitudes are
      as reported and are not converted. See
      <NuxtLink to="/about" class="underline decoration-fez-600 underline-offset-4 hover:text-fez-50">sources and method</NuxtLink>.
    </p>
    </template>
    <p v-else-if="error" class="mt-6 text-sm text-fez-400">The zone profiles could not be loaded ({{ error }}).</p>
    <p v-else class="mt-6 text-sm text-fez-400">No zone profiles yet.</p>
  </div>
</template>

<script setup lang="ts">
import type { ZoneProfile } from "~/composables/useZones";
import { zoneLabel } from "~/composables/useQuakes";
import { breadcrumbs, datasetBase, download, organization } from "~/data/schema";

const route = useRoute();
const name = String(route.params.zone).toUpperCase();

const { data: zones, error } = await useZones();
const zone = computed<ZoneProfile | undefined>(() => zones.value?.zones.find((z) => z.name === name));
if (zones.value && !zone.value) throw createError({ statusCode: 404, statusMessage: "Zone not found", fatal: true });

const base = useRuntimeConfig().app.baseURL;
const site = useRuntimeConfig().public.siteUrl;

const stats = computed(() => {
  const z = zone.value;
  if (!z) return [];
  return [
    { label: "Stored events", value: z.n.toLocaleString("en-GB"), note: z.t_min && z.t_max ? `${z.t_min.slice(0, 10)} to ${z.t_max.slice(0, 10)}` : "" },
    { label: "Largest", value: z.largest != null ? `M${z.largest.toFixed(1)}` : "–", note: "" },
    { label: "Trace length", value: `${z.length_km.toLocaleString("en-GB", { maximumFractionDigits: 0 })} km`, note: "" },
    { label: "Buffer half-width", value: `${z.width_km} km`, note: "" },
    { label: "Deepest event", value: z.d_max > 0 ? `${z.d_max.toFixed(0)} km` : "–", note: "" },
  ];
});

const label = computed(() => (zone.value ? zoneLabel(zone.value.name) : ""));
const title = computed(() => `${label.value} fault zone: plan map, time and depth sections | FEZfm`);
const description = computed(() => {
  const z = zone.value;
  if (!z) return `Seismicity profile of the ${label.value} fault zone.`;
  return `${z.n.toLocaleString("en-GB")} earthquakes of the merged USGS, EMSC and ISC catalogue in the ${label.value} zone${z.largest != null ? `, largest M${z.largest.toFixed(1)}` : ""}, projected onto the ${z.length_km.toLocaleString("en-GB", { maximumFractionDigits: 0 })} km trace with time and depth sections.`;
});
usePageSeo(() => ({ path: `/zones/${name}/`, title: title.value, description: description.value }));

useJsonLd(() => {
  const items: Record<string, unknown>[] = [organization];
  if (zone.value) {
    const z = zone.value;
    items.push(
      {
        "@type": "Dataset",
        "@id": `${site}/zones/${z.name}/#dataset`,
        name: `${label.value} fault-zone seismicity profile`,
        description: description.value,
        url: `${site}/zones/${z.name}/`,
        ...(zones.value ? { dateModified: zones.value.generated_at } : {}),
        ...datasetBase(),
        distribution: [
          download(`${site}/data/zones.json`, "All zone profiles, JSON"),
          download(`${site}/data/zones/${z.name}.csv`, `${label.value} zone events, CSV`),
        ],
      },
      breadcrumbs(site, [
        { name: "FEZfm", path: "/" },
        { name: "Fault zones", path: "/zones/" },
        { name: label.value, path: `/zones/${z.name}/` },
      ])
    );
  }
  return items;
});
</script>
