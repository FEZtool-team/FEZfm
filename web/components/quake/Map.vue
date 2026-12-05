<template>
  <!-- isolate: Leaflet's panes use z-index 200-700; keep them under the fixed navbar. -->
  <div class="relative isolate overflow-hidden rounded-lg border border-glass bg-fez-950">
    <div ref="el" class="fezfm-map h-full w-full" role="region" aria-label="Fault map" />

    <QuakeLegend v-model:layers="layers" :scale="zoomScale(zoom)" class="absolute bottom-3 left-3 z-[1000]" />

    <div v-if="heatOn" class="pointer-events-none absolute bottom-3 left-1/2 z-[1000] -translate-x-1/2">
      <p class="whitespace-nowrap rounded-md border border-glass bg-fez-900/85 px-3 py-1.5 text-[11px] text-fez-300 backdrop-blur">
        Each number is the event count in that area · zoom in to see individual events
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import type * as Leaflet from "leaflet";
import type { Quake } from "~/composables/useQuakes";
import type { MapLayers } from "~/composables/useTokens";

const props = withDefaults(defineProps<{ events: Quake[]; selected?: string | null; heat?: { levels: Record<string, number[][]> } | null }>(), {
  selected: null,
  heat: null,
});
const emit = defineEmits<{ select: [id: string]; view: [v: { zoom: number; bounds: Leaflet.LatLngBounds }] }>();

// One world view, centred on the prime meridian and a little north.
const VIEW = { center: [20, 10] as [number, number], zoom: 2 };
const zoom = ref(VIEW.zoom);
const layers = ref<MapLayers>({ relief: false, plates: true, faults: true, zones: true });

// Vector layers and markers are drawn three times, one world apart, so the
// Pacific-centred view and panning across the antimeridian show no gaps.
const COPIES = [-360, 0, 360];
// GEBCO tiles: zooms 0-5 worldwide, 6-7 for this box only (collector/scripts/gebco_tiles.py).
const DETAIL_BOX: [[number, number], [number, number]] = [[20, 38], [44, 68]];

const el = ref<HTMLDivElement>();
const theme = useResolvedTheme();
const base = useRuntimeConfig().app.baseURL;
const now = useState<number>("now");

let L: typeof Leaflet | undefined;
let map: Leaflet.Map | undefined;
let quakeRenderer: Leaflet.Canvas | undefined;
let relief: Leaflet.LayerGroup | undefined;
let land: Leaflet.FeatureGroup | undefined;
let gem: Leaflet.FeatureGroup | undefined;
let plates: Leaflet.FeatureGroup | undefined;
let zones: Leaflet.FeatureGroup | undefined;
let quakes: Leaflet.LayerGroup | undefined;
let poles: Leaflet.LayerGroup | undefined;
// Every event is a ball marker; ones with a mechanism carry the SVG beach ball.
const markers = new Map<string, { q: Quake; balls: Leaflet.Marker[]; halos: Leaflet.CircleMarker[] }>();
// Set when the selection comes from a click on the map, so the map does not fly.
let clickedId: string | null = null;

const escapeHtml = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const coord = (v: number, pos: string, neg: string) => `${Math.abs(v).toFixed(2)}° ${v >= 0 ? pos : neg}`;

// A popup row is plain text unless `html` is set; link markup carries only
// URLs that were escaped when the href was built.
type PopupRow = { label: string; value?: string; html?: string };
const link = (href: string, text: string) =>
  `<a href="${escapeHtml(href)}" target="_blank" rel="noopener">${escapeHtml(text)}</a>`;

const popupHtml = (q: Quake) => {
  const links = q.sources
    .map((s) => (s.url ? link(s.url, SOURCE_LABELS[s.name] ?? s.name) : (SOURCE_LABELS[s.name] ?? s.name)))
    .join(" · ");
  const rows: PopupRow[] = [
    { label: "Time", value: `${utc(q.t)} · ${ago(q.t, now.value)}` },
    { label: "Magnitude", value: q.mag != null ? `${q.mag.toFixed(1)}${q.magType ? ` ${q.magType}` : ""}` : "Unknown" },
    { label: "Depth", value: q.depth != null ? `${q.depth.toFixed(1)} km` : "Unknown" },
    { label: "Location", value: `${coord(q.lat, "N", "S")}, ${coord(q.lon, "E", "W")}` },
  ];
  if (q.cmt) {
    const source = q.cmt.source ?? "CMT";
    rows.push({
      label: "Focal mechanism",
      html: link(
        q.cmt.url,
        `Mw ${q.cmt.mw?.toFixed(1) ?? "?"} · strike ${q.cmt.strike ?? "?"}°, dip ${q.cmt.dip ?? "?"}°, rake ${q.cmt.rake ?? "?"}°`
      ),
    });
    rows.push({ label: "Solution", value: source });
  }
  if (q.zone) rows.push({ label: "Fault zone", value: `${zoneLabel(q.zone)}${q.zoneKm != null ? `, ${q.zoneKm} km from trace` : ""}` });
  if (q.wf) rows.push({ label: "Waveforms", html: link(`${base}data/${q.wf}`, "Trace plot (3 nearest stations)") });
  rows.push({ label: "Preferred", value: SOURCE_LABELS[q.src] ?? q.src });
  const tags = [q.sig && "Significant", q.sequence && "Active sequence", q.zone && zoneLabel(q.zone)].filter(Boolean);
  return `<p class="fezfm-popup-title">${escapeHtml(q.headline)}</p>
    <dl class="fezfm-popup-grid">${rows
      .map((r) => `<dt>${escapeHtml(r.label)}</dt><dd>${r.html ?? escapeHtml(r.value ?? "")}</dd>`)
      .join("")}</dl>
    ${tags.length ? `<p class="fezfm-popup-tags">${tags.map((t) => `<span>${escapeHtml(String(t))}</span>`).join("")}</p>` : ""}
    <p class="fezfm-popup-links">Reported by ${links}</p>`;
};

// Over the relief, borders and faults are dark ink; on the plain basemap they use the theme tokens.
const landStyle = () =>
  layers.value.relief
    ? { color: token("map-ink"), weight: 0.5, opacity: 0.45, fill: false }
    : { color: token("fez-600"), weight: 0.6, opacity: 0.9, fill: true, fillColor: token("fez-800"), fillOpacity: 1 };
const gemStyle = () =>
  layers.value.relief ? { color: token("map-ink"), weight: 0.8, opacity: 0.55 } : { color: token("fez-400"), weight: 0.8, opacity: 0.45 };
const plateStyle = (f?: GeoJSON.Feature) => ({
  color: token("map-plate"),
  weight: f?.properties?.subduction ? 1.8 : 1.1,
  opacity: 0.75,
});
const zoneStyle = () => ({ color: token("fm-400"), weight: 2, opacity: 0.8, dashArray: "6 4" });

const radius = (q: Quake) => magRadius(q.mag) * zoomScale(zoom.value);
const haloStyle = (q: Quake) => ({
  renderer: quakeRenderer,
  radius: radius(q) * 1.9,
  fillColor: token("fm-500"),
  fillOpacity: 0.16,
  color: token("fm-400", 0.6),
  weight: 1,
  interactive: false,
});

/** Ball diameter (px); a beach ball needs a little more room than a plain ball. */
const ballSize = (q: Quake) => (q.cmt ? Math.max(24, radius(q) * 2.4) : Math.max(14, radius(q) * 2)) * zoomScale(zoom.value);
/**
 * The ball marker: the beach ball for events with a mechanism, otherwise a
 * neutral ball (depth-coloured core, magnitude size) that reads as "no
 * mechanism known" rather than as a second kind of symbol.
 */
const ballIcon = (q: Quake, selected: boolean) => {
  const d = Math.round(ballSize(q));
  const ring = selected ? token("fez-50") : q.sig ? token("fm-300") : token("map-ink", 0.9);
  const html = q.cmt
    ? `<img src="${escapeHtml(`${base}data/${q.cmt.beachball}`)}" alt="Beach ball (${escapeHtml(q.cmt.source ?? "CMT")} focal mechanism)" width="${d}" height="${d}">`
    : `<svg width="${d}" height="${d}" viewBox="0 0 100 100" aria-hidden="true">
         <circle cx="50" cy="50" r="46" fill="${depthColor(q.depth)}" fill-opacity="0.55" stroke="${ring}" />
         <circle cx="50" cy="50" r="16" fill="${depthColor(q.depth)}" stroke="${ring}" stroke-width="1.5" />
       </svg>`;
  return L!.divIcon({
    className: `fezfm-beachball${selected ? " fezfm-beachball--selected" : ""}${q.cmt ? "" : " fezfm-beachball--plain"}`,
    html,
    iconSize: [d, d],
    iconAnchor: [d / 2, d / 2],
  });
};
/** Marker z-index: larger magnitudes above, the selected event on top of all. */
const ballZ = (q: Quake, selected: boolean) => Math.round((q.mag ?? 0) * 1000) + (selected ? 10000 : 0);

/** "North Pole" and "South Pole" on the self-hosted basemap, which carries no place names. */
const poleMarker = (lat: number, label: string) =>
  L!.marker([lat, 0], {
    interactive: false,
    keyboard: false,
    icon: L!.divIcon({ className: "fezfm-pole-label", html: escapeHtml(label), iconSize: [0, 0], iconAnchor: [0, 0] }),
  });

const drawPoles = () => {
  if (!L || !map) return;
  poles?.remove();
  poles = L.layerGroup(
    COPIES.flatMap((off) => [
      poleMarker(84, "North Pole").setLatLng([84, off]),
      poleMarker(-84, "South Pole").setLatLng([-84, off]),
    ])
  );
  poles.addTo(map);
};

/** Three copies of a GeoJSON layer, one world apart. */
const wrapped = (data: GeoJSON.GeoJsonObject, opts: Leaflet.GeoJSONOptions) =>
  L!.featureGroup(COPIES.map((off) => L!.geoJSON(data, { ...opts, coordsToLatLng: (c) => L!.latLng(c[1], c[0] + off) })));

const drawQuakes = () => {
  if (!L || !map) return;
  quakes?.remove();
  markers.clear();
  quakes = L.layerGroup();
  // Small first so large events draw on top.
  const sorted = [...props.events].sort((a, b) => (a.mag ?? 0) - (b.mag ?? 0));
  for (const q of sorted) {
    const entry = { q, balls: [] as Leaflet.Marker[], halos: [] as Leaflet.CircleMarker[] };
    const click = () => {
      clickedId = q.id;
      if (q.id === props.selected) openPopup(q);
      else emit("select", q.id);
    };
    for (const off of COPIES) {
      const latlng = [q.lat, q.lon + off] as [number, number];
      if (q.sig) entry.halos.push(L.circleMarker(latlng, haloStyle(q)).addTo(quakes));
      // Every event is a ball: its beach ball when a mechanism is known, else a neutral ball.
      const m = L.marker(latlng, {
        icon: ballIcon(q, q.id === props.selected),
        zIndexOffset: ballZ(q, q.id === props.selected),
      });
      m.bindTooltip(q.headline, { direction: "top", offset: [0, -4], className: "fezfm-quake-tip" });
      m.on("click", click);
      entry.balls.push(m.addTo(quakes));
    }
    markers.set(q.id, entry);
  }
  quakes.addTo(map);
};

const resize = () => {
  for (const { q, halos, balls } of markers.values()) {
    for (const h of halos) h.setRadius(radius(q) * 1.9);
    for (const b of balls) b.setIcon(ballIcon(q, q.id === props.selected));
  }
};

// The archive heatmap: counts per cell at a level close to the zoom. Drawn on
// a canvas in the heat pane so thousands of cells cost one repaint. Cells big
// enough on screen also show their count as a number; zooming in past the
// heatmap loads the individual events instead.
let heatLayer: (Leaflet.Layer & { redraw?: () => void }) | undefined;
const HEAT_MAX_ZOOM = 7.5;
const heatLevel = (z: number) => Math.min(7, Math.max(2, Math.round(z)));
const heatOn = computed(() => !!props.heat && zoom.value < HEAT_MAX_ZOOM);

const drawHeatCanvas = (canvas: HTMLCanvasElement, map: Leaflet.Map) => {
  const heat = props.heat;
  if (!heat) return;
  const level = heat.levels[String(heatLevel(map.getZoom()))];
  if (!level || !level.length) return;
  const size = map.getSize();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(size.x * dpr);
  canvas.height = Math.round(size.y * dpr);
  canvas.style.width = `${size.x}px`;
  canvas.style.height = `${size.y}px`;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, size.x, size.y);
  const ny = level.length;
  const nx = level[0]?.length ?? 0;
  if (!nx) return;
  let max = 0;
  for (const row of level) for (const n of row) if (n > max) max = n;
  if (!max) return;
  const [r, g, b] = token("fm-500").match(/\d+/g)!.map(Number);
  const ring = token("fm-400", 0.9);
  const textFill = token("fez-50");
  // Count bubbles: one circle per non-empty cell, area growing with the count,
  // the number inside when it fits. Small counts are plain dots.
  const radius = (n: number) => Math.min(30, 4 + 3.6 * Math.sqrt(n));
  const cells: { x: number; y: number; n: number }[] = [];
  for (let y = 0; y < ny; y++) {
    const row = level[y];
    for (let x = 0; x < nx; x++) if (row[x]) cells.push({ x, y, n: row[x] });
  }
  // Largest first, and skip any cell whose bubble would sit under an already
  // drawn one, so neighbouring counts never stack into an unreadable blob.
  cells.sort((a, b) => b.n - a.n);
  const placed: { x: number; y: number; rr: number }[] = [];
  const bucket = 64;
  const grid = new Map<number, number[]>();
  const collide = (px: number, py: number, rr: number) => {
    const bx = Math.floor(px / bucket);
    const by = Math.floor(py / bucket);
    for (let gy = by - 1; gy <= by + 1; gy++) {
      for (let gx = bx - 1; gx <= bx + 1; gx++) {
        for (const i of grid.get(gy * 1000 + gx) ?? []) {
          const o = placed[i];
          const dx = o.x - px;
          const dy = o.y - py;
          if (dx * dx + dy * dy < (o.rr + rr) * (o.rr + rr)) return true;
        }
      }
    }
    return false;
  };
  const logMax = Math.log1p(max);
  for (const c of cells) {
    const lat = 90 - ((c.y + 0.5) / ny) * 180;
    const lng = -180 + ((c.x + 0.5) / nx) * 360;
    const rr = radius(c.n);
    const alpha = 0.3 + 0.42 * (Math.log1p(c.n) / logMax);
    for (const off of COPIES) {
      const p = map.latLngToContainerPoint([lat, lng + off]);
      if (p.x < -40 || p.x > size.x + 40 || p.y < -40 || p.y > size.y + 40) continue;
      if (collide(p.x, p.y, rr + 2)) continue;
      ctx.beginPath();
      ctx.arc(p.x, p.y, rr, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${r}, ${g}, ${b}, ${alpha})`;
      ctx.fill();
      ctx.lineWidth = 1;
      ctx.strokeStyle = ring;
      ctx.stroke();
      placed.push({ x: p.x, y: p.y, rr });
      const bx = Math.floor(p.x / bucket);
      const by = Math.floor(p.y / bucket);
      const key = by * 1000 + bx;
      grid.set(key, [...(grid.get(key) ?? []), placed.length - 1]);
      if (rr >= 12) {
        ctx.font = `500 ${Math.min(15, Math.max(9, Math.round(rr * 0.72)))}px Poppins, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = textFill;
        ctx.fillText(c.n.toLocaleString("en-GB"), p.x, p.y + 0.5);
      }
    }
  }
};

const makeHeatLayer = () => {
  if (!L) return undefined;
  const Layer = L.Layer.extend({
    initialize(fn: () => void) {
      (this as any)._drawHeat = fn;
    },
    onAdd(map: Leaflet.Map) {
      (this as any)._map = map;
      const c = L!.DomUtil.create("canvas", "fezfm-heat") as HTMLCanvasElement;
      c.style.position = "absolute";
      c.style.left = "0";
      c.style.top = "0";
      c.style.pointerEvents = "none";
      (this as any)._canvas = c;
      map.getPane("heat")!.appendChild(c);
      map.on("moveend zoomend resize", (this as any)._redraw, this);
      (this as any)._redraw();
    },
    onRemove(map: Leaflet.Map) {
      map.off("moveend zoomend resize", (this as any)._redraw, this);
      (this as any)._canvas.remove();
    },
    _redraw() {
      (this as any)._drawHeat((this as any)._canvas, (this as any)._map);
    },
    redraw() {
      (this as any)._redraw();
    },
  });
  return new (Layer as any)(drawHeatCanvas) as Leaflet.Layer & {
    redraw: () => void;
  };
};

/** Longitude of the copy of `lon` nearest the map centre. */
const nearLon = (lon: number) => {
  const c = map!.getCenter().lng;
  return lon + Math.round((c - lon) / 360) * 360;
};

const openPopup = (q: Quake) => {
  if (!map || !L) return;
  L.popup({ offset: [0, -4], maxWidth: 300, minWidth: 220, autoPanPaddingTopLeft: [16, 140] }).setLatLng([q.lat, nearLon(q.lon)]).setContent(popupHtml(q)).openOn(map);
};

const applyLayers = () => {
  if (!map) return;
  const show = (layer: Leaflet.Layer | undefined, on: boolean) => layer && (on ? layer.addTo(map!) : layer.remove());
  show(relief, layers.value.relief);
  show(plates, layers.value.plates);
  show(gem, layers.value.faults);
  show(zones, layers.value.zones);
  land?.setStyle(landStyle as Leaflet.PathOptions);
  gem?.setStyle(gemStyle as Leaflet.PathOptions);
};

const restyle = () => {
  // Leaflet accepts a style function here at runtime, but its TS types only allow PathOptions.
  land?.setStyle(landStyle as Leaflet.PathOptions);
  gem?.setStyle(gemStyle as Leaflet.PathOptions);
  plates?.setStyle(plateStyle as unknown as Leaflet.PathOptions);
  zones?.setStyle(zoneStyle as Leaflet.PathOptions);
  drawQuakes();
};

const onZoom = () => {
  zoom.value = map?.getZoom() ?? zoom.value;
  el.value?.classList.toggle("fezfm-zoom-low", zoom.value < 5);
  resize();
};

const emitView = () => {
  if (map) emit("view", { zoom: map.getZoom(), bounds: map.getBounds() });
};

onMounted(async () => {
  L = (await import("leaflet")).default;
  map = L.map(el.value!, {
    preferCanvas: true,
    zoomSnap: 0.5,
    worldCopyJump: true,
    zoomControl: false,
    minZoom: 1,
    maxZoom: 9,
  }).setView(VIEW.center, VIEW.zoom);
  L.control.zoom({ position: "topright" }).addTo(map);
  map.attributionControl.setPrefix(false);
  map.attributionControl.addAttribution(
    [
      'Relief: <a href="https://www.gebco.net/">GEBCO Grid</a>',
      'Plates: <a href="https://doi.org/10.1029/2001GC000252">Bird 2003</a>',
      'Faults: <a href="https://github.com/GEMScienceTools/gem-global-active-faults">GEM</a>',
      'Countries: <a href="https://www.naturalearthdata.com/">Natural Earth</a>',
    ].join(" · ")
  );

  // One canvas per pane keeps the drawing order fixed whatever loads first.
  for (const [name, z] of [["land", 250], ["heat", 405], ["faults", 410], ["plates", 420], ["zones", 430], ["quakes", 450]] as const) {
    map.createPane(name).style.zIndex = String(z);
  }
  quakeRenderer = L.canvas({ pane: "quakes", tolerance: 6 });

  // Self-hosted GEBCO relief, so the map needs no tile service.
  const tiles = `${base}layers/gebco/{z}/{x}/{y}.webp`;
  relief = L.layerGroup([
    L.tileLayer(tiles, { maxNativeZoom: 5, maxZoom: 9 }),
    L.tileLayer(tiles, { minZoom: 6, minNativeZoom: 6, maxNativeZoom: 7, maxZoom: 9, bounds: L.latLngBounds(DETAIL_BOX) }),
  ]);

  map.on("zoomend", onZoom);
  onZoom();
  drawQuakes();
  drawPoles();
  // The archive page fetches event cells for the current view.
  map.on("moveend", emitView);
  emitView();

  const [landData, gemData, plateData, zoneData] = await Promise.all(
    ["layers/countries.geojson", "layers/gem_active_faults.geojson", "layers/plate_boundaries.geojson", "data/fault_zones.geojson"].map((f) =>
      fetch(`${base}${f}`).then((r) => r.json())
    )
  );
  if (!map) return;
  land = wrapped(landData, { pane: "land", style: landStyle, interactive: false }).addTo(map);
  gem = wrapped(gemData, { pane: "faults", style: gemStyle, interactive: false });
  plates = wrapped(plateData, { pane: "plates", style: plateStyle as Leaflet.StyleFunction, interactive: false });
  zones = wrapped(zoneData, {
    pane: "zones",
    style: zoneStyle,
    onEachFeature: (f, layer) =>
      layer.bindTooltip(f.properties.name, { permanent: true, direction: "center", className: "fezfm-zone-label" }),
  });
  applyLayers();
});

onUnmounted(() => {
  map?.remove();
  map = undefined;
});

watch(() => props.events, drawQuakes);
watch(layers, applyLayers, { deep: true });

// Below zoom 8 the archive page shows the density heatmap instead of markers.
watch([() => props.heat, zoom], () => {
  if (!map || !L) return;
  const on = !!props.heat && zoom.value < HEAT_MAX_ZOOM;
  if (on && !heatLayer) {
    heatLayer = makeHeatLayer();
    heatLayer?.addTo(map);
  } else if (!on && heatLayer) {
    heatLayer.remove();
    heatLayer = undefined;
  } else if (heatLayer) {
    heatLayer.redraw?.();
  }
});

watch(
  () => props.selected,
  (id, prev) => {
    if (!map || !L) return;
    const old = prev ? markers.get(prev) : undefined;
    old?.balls.forEach((b) => b.setIcon(ballIcon(old.q, false)).setZIndexOffset(ballZ(old.q, false)));
    const entry = id ? markers.get(id) : undefined;
    const fromMap = clickedId === id;
    clickedId = null;
    if (!entry) return;
    const q = entry.q;
    entry.balls.forEach((b) => b.setIcon(ballIcon(q, true)).setZIndexOffset(ballZ(q, true)));
    if (!fromMap) map.flyTo([q.lat, nearLon(q.lon)], Math.max(map.getZoom(), q.region ? 6 : 4), { duration: 0.8 });
    openPopup(q);
  }
);

watch(theme, restyle);
</script>
