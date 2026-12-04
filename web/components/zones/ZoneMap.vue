<template>
  <div class="relative isolate overflow-hidden rounded-lg border border-glass bg-fez-950">
    <div ref="el" class="fezfm-zone-map h-[440px] w-full" role="region" aria-label="Fault-zone plan map" />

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

const props = defineProps<{ zone: ZoneProfile }>();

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

const escapeHtml = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const popupHtml = (e: { t: string; m: number | null; d: number | null; x: number }) => {
  const rows: [string, string][] = [
    ["Time", `${e.t.slice(0, 16).replace("T", " ")} UTC`],
    ["Magnitude", e.m != null ? `M${e.m.toFixed(1)}` : "Unknown"],
    ["Depth", e.d != null ? `${e.d.toFixed(1)} km` : "Unknown"],
    ["Along the trace", `${e.x.toFixed(0)} km from the start`],
  ];
  return `<dl class="fezfm-popup-grid">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${escapeHtml(v)}</dd>`).join("")}</dl>`;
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
  const sorted = [...props.zone.events].sort((a, b) => (a.m ?? 0) - (b.m ?? 0));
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
  const trace = props.zone.trace.map(([lon, lat]) => [lat, lon] as [number, number]);
  map = L.map(el.value!, {
    preferCanvas: true,
    zoomSnap: 0.5,
    worldCopyJump: true,
    zoomControl: false,
    minZoom: 2,
    maxZoom: 9,
  }).fitBounds(L.latLngBounds(trace), { padding: [30, 30] });
  L.control.zoom({ position: "bottomright" }).addTo(map);
  map.attributionControl.setPrefix(false);
  map.attributionControl.addAttribution(
    [
      'Relief: <a href="https://www.gebco.net/">GEBCO Grid</a>',
      'Countries: <a href="https://www.naturalearthdata.com/">Natural Earth</a>',
      'Zones: <a href="https://github.com/FEZtool-team/FEZfm">FEZfm</a>',
    ].join(" · ")
  );

  for (const [name, z] of [["land", 250], ["zones", 410], ["trace", 420], ["quakes", 450]] as const) {
    map.createPane(name).style.zIndex = String(z);
  }
  renderer = L.canvas({ pane: "quakes", tolerance: 6 });

  const tiles = `${base}layers/gebco/{z}/{x}/{y}.webp`;
  // Detail tiles (zooms 6-7) exist only for the Middle East box (collector/scripts/gebco_tiles.py).
  const DETAIL_BOX: [[number, number], [number, number]] = [[20, 38], [44, 68]];
  reliefLayer = L.layerGroup([
    L.tileLayer(tiles, { maxNativeZoom: 5, maxZoom: 9 }),
    L.tileLayer(tiles, { minZoom: 6, minNativeZoom: 6, maxNativeZoom: 7, maxZoom: 9, bounds: L.latLngBounds(DETAIL_BOX) }),
  ]);

  const [countries, zoneData] = await Promise.all(
    ["layers/countries.geojson", "data/fault_zones.geojson"].map((f) => fetch(`${base}${f}`).then((r) => r.json()))
  );
  if (!map) return;

  land = L.geoJSON(countries, { pane: "land", style: landStyle as Leaflet.PathOptions, interactive: false }).addTo(map);
  // The other zones, faint, for context.
  L.geoJSON(zoneData, {
    pane: "zones",
    style: () => ({ color: token("fez-600"), weight: 1, opacity: 0.7 }),
    filter: (f: GeoJSON.Feature) => f.properties?.name !== props.zone.name,
    interactive: false,
  }).addTo(map);
  // This zone, bold, with its buffer labelled.
  L.polyline(trace, { pane: "trace", color: token("fm-400"), weight: 3, opacity: 0.95 })
    .bindTooltip(`${props.zone.name} zone, ${props.zone.width_km} km half-width`, {
      permanent: true,
      direction: "center",
      className: "fezfm-zone-label",
    })
    .addTo(map);

  applyRelief();
  drawEvents();
  map.on("zoomend", () => {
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
