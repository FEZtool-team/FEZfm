<template>
  <div class="relative isolate overflow-hidden rounded-lg border border-glass bg-fez-950">
    <div ref="el" class="fezfm-region-map h-[440px] w-full" role="region" :aria-label="`${region} fault zones plan map`" />

    <label
      class="absolute right-3 top-3 z-[1000] flex cursor-pointer items-center gap-2 rounded-full border border-glass bg-fez-900/85 px-3 py-1.5 text-xs text-fez-300 backdrop-blur"
    >
      <input v-model="relief" type="checkbox" class="h-3 w-3 accent-fm-500" />
      GEBCO relief
    </label>
  </div>
</template>

<script setup lang="ts">
import type * as Leaflet from "leaflet";
import type { ZoneProfile } from "~/composables/useZones";
import { depthColor, magRadius, zoomScale, token } from "~/composables/useTokens";

const props = defineProps<{ region: string; zones: ZoneProfile[] }>();

const el = ref<HTMLDivElement>();
const relief = ref(true);
const base = useRuntimeConfig().app.baseURL;

let L: typeof Leaflet | undefined;
let map: Leaflet.Map | undefined;
let renderer: Leaflet.Canvas | undefined;
let reliefLayer: Leaflet.LayerGroup | undefined;
let land: Leaflet.GeoJSON | undefined;
let markers: Leaflet.CircleMarker[] = [];
let zoom = 5;

const regionZones = computed(() => props.zones.filter((z) => z.region === props.region));
const events = computed(() =>
  regionZones.value.flatMap((z) => z.events.map((e) => ({ ...e, zone: z.name })))
);

const zoneColor = (i: number) => `hsl(${(i * 47 + 12) % 360} 65% 55%)`;

const escapeHtml = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const popupHtml = (e: { zone: string; t: string; m: number | null; d: number | null }) => {
  const rows: [string, string][] = [
    ["Zone", escapeHtml(e.zone)],
    ["Time", `${e.t.slice(0, 16).replace("T", " ")} UTC`],
    ["Magnitude", e.m != null ? `M${e.m.toFixed(1)}` : "Unknown"],
    ["Depth", e.d != null ? `${e.d.toFixed(1)} km` : "Unknown"],
  ];
  return `<dl class="fezfm-popup-grid">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
};

const landStyle = () =>
  relief.value
    ? { color: token("map-ink"), weight: 0.5, opacity: 0.45, fill: false }
    : { color: token("fez-600"), weight: 0.6, opacity: 0.9, fill: true, fillColor: token("fez-800"), fillOpacity: 1 };

const drawEvents = () => {
  if (!L || !map) return;
  markers.forEach((m) => m.remove());
  markers = [];
  const scale = zoomScale(zoom);
  const sorted = [...events.value].sort((a, b) => (a.m ?? 0) - (b.m ?? 0));
  for (const e of sorted) {
    const m = L.circleMarker([e.lat, e.lon], {
      renderer,
      radius: magRadius(e.m) * scale,
      fillColor: depthColor(e.d),
      fillOpacity: 0.9,
      color: token("map-ink", 0.85),
      weight: 0.75,
    });
    m.bindTooltip(e.m != null ? `M${e.m.toFixed(1)} · ${e.d != null ? `${e.d.toFixed(0)} km` : "depth unknown"}` : "Event", {
      direction: "top",
      offset: [0, -4],
      className: "fezfm-quake-tip",
    });
    m.bindPopup(popupHtml(e), { offset: [0, -4], maxWidth: 260, minWidth: 200 });
    m.addTo(map);
    markers.push(m);
  }
};

onMounted(async () => {
  L = (await import("leaflet")).default;
  const leaflet = L;
  const traces = regionZones.value.map((z) => z.trace.map(([lon, lat]) => [lat, lon] as [number, number]));
  if (!traces.length) return;
  map = leaflet
    .map(el.value!, {
      preferCanvas: true,
      zoomSnap: 0.5,
      worldCopyJump: true,
      zoomControl: false,
      minZoom: 2,
      maxZoom: 9,
    })
    .fitBounds(leaflet.latLngBounds(traces.flat()), { padding: [30, 30] });
  const mmap = map;
  leaflet.control.zoom({ position: "bottomright" }).addTo(mmap);
  mmap.attributionControl.setPrefix(false);
  mmap.attributionControl.addAttribution(
    [
      'Relief: <a href="https://www.gebco.net/">GEBCO Grid</a>',
      'Countries: <a href="https://www.naturalearthdata.com/">Natural Earth</a>',
      'Zones: <a href="https://github.com/FEZtool-team/FEZfm">FEZfm</a>',
    ].join(" · ")
  );

  for (const [name, z] of [["land", 250], ["zones", 410], ["quakes", 450]] as const) {
    mmap.createPane(name).style.zIndex = String(z);
  }
  renderer = leaflet.canvas({ pane: "quakes", tolerance: 6 });

  const tiles = `${base}layers/gebco/{z}/{x}/{y}.webp`;
  // Detail tiles (zooms 6-7) exist only for the Middle East box (collector/scripts/gebco_tiles.py).
  const DETAIL_BOX: [[number, number], [number, number]] = [[20, 38], [44, 68]];
  reliefLayer = leaflet.layerGroup([
    leaflet.tileLayer(tiles, { maxNativeZoom: 5, maxZoom: 9 }),
    leaflet.tileLayer(tiles, { minZoom: 6, minNativeZoom: 6, maxNativeZoom: 7, maxZoom: 9, bounds: leaflet.latLngBounds(DETAIL_BOX) }),
  ]);
  reliefLayer.addTo(mmap);

  const countries = await fetch(`${base}layers/countries.geojson`).then((r) => r.json());
  if (!map) return;

  land = leaflet.geoJSON(countries, { pane: "land", style: landStyle as Leaflet.PathOptions, interactive: false }).addTo(mmap);
  // Zones of the other regions, faint, for context.
  for (const z of props.zones) {
    if (z.region === props.region) continue;
    leaflet
      .polyline(
        z.trace.map(([lon, lat]) => [lat, lon] as [number, number]),
        { pane: "zones", color: token("fez-600"), weight: 1, opacity: 0.5, interactive: false }
      )
      .addTo(mmap);
  }
  // This region's zones, bold and labelled (permanent labels only when they fit).
  const permanent = regionZones.value.length <= 8;
  regionZones.value.forEach((z, i) => {
    leaflet
      .polyline(
        z.trace.map(([lon, lat]) => [lat, lon] as [number, number]),
        { pane: "zones", color: zoneColor(i), weight: 3, opacity: 0.95 }
      )
      .bindTooltip(z.name, {
        permanent,
        direction: "center",
        className: "fezfm-zone-label",
        opacity: permanent ? 1 : undefined,
      })
      .addTo(mmap);
  });

  applyRelief();
  drawEvents();
  mmap.on("zoomend", () => {
    zoom = map!.getZoom();
    drawEvents();
  });
});

const applyRelief = () => {
  if (!map || !reliefLayer) return;
  relief.value ? reliefLayer.addTo(map) : reliefLayer.remove();
  land?.setStyle(landStyle as Leaflet.PathOptions);
};

watch(relief, applyRelief);

onUnmounted(() => {
  map?.remove();
  map = undefined;
});
</script>
