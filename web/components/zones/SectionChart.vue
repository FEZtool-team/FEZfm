<template>
  <svg :viewBox="`0 0 ${W} ${H}`" class="h-auto w-full" role="img" :aria-label="ariaLabel">
    <text :x="pad.l" :y="16" class="fill-fez-100" :style="titleFont">
      {{ mode === "depth" ? "Depth section" : "Time section" }}, {{ zoneLabel(zoneName) }} · {{ span }}
    </text>
    <!-- kink lines: trace segment boundaries -->
    <g v-for="(k, i) in kinks" :key="`kink-${i}`">
      <line :x1="pad.l" :y1="y(k)" :x2="W - pad.r" :y2="y(k)" class="stroke-glass-strong" stroke-width="1" stroke-dasharray="5 4" />
    </g>

    <!-- y ticks: distance along the trace -->
    <g v-for="t in yTicks" :key="`y-${t}`">
      <line :x1="pad.l" :y1="y(t)" :x2="W - pad.r" :y2="y(t)" class="stroke-glass" stroke-width="1" />
      <text :x="pad.l - 6" :y="y(t) + 3" text-anchor="end" class="fill-fez-400" :style="font">{{ t }}</text>
    </g>

    <!-- x ticks: time or depth -->
    <g v-for="t in xTicks" :key="`x-${t.v}`">
      <line :x1="px(t.v)" :y1="H - pad.b" :x2="px(t.v)" :y2="H - pad.b + 4" class="stroke-glass-strong" stroke-width="1" />
      <text :x="px(t.v)" :y="H - pad.b + 16" text-anchor="middle" class="fill-fez-400" :style="font">{{ t.label }}</text>
    </g>

    <!-- events: larger magnitudes first so the small ones stay visible -->
    <g v-for="(e, i) in points" :key="`e-${i}`">
      <circle
        :cx="px(e.x)"
        :cy="y(e.xKm)"
        :r="e.r"
        :class="e.fill"
        class="stroke-map-ink"
        stroke-width="0.75"
      >
        <title>{{ e.tip }}</title>
      </circle>
    </g>

    <!-- depth legend -->
    <g v-for="(s, i) in depthLegend" :key="`dl-${i}`">
      <circle :cx="W - pad.r - 76 + i * 34" :cy="pad.t + 8" r="5" :class="s.fill" class="stroke-map-ink" stroke-width="0.75" />
      <text :x="W - pad.r - 76 + i * 34" :y="pad.t + 22" text-anchor="middle" class="fill-fez-400" :style="font">{{ s.label }}</text>
    </g>
    <text :x="W - pad.r - 76 - 22" :y="pad.t + 22" text-anchor="end" class="fill-fez-400" :style="font">depth, km</text>

    <!-- magnitude legend -->
    <g v-for="(m, i) in magLegend" :key="`ml-${i}`">
      <circle :cx="W - pad.r - 76 + m.x" :cy="pad.t + 34" :r="m.r" class="fill-none stroke-fez-300" stroke-width="1" />
      <text :x="W - pad.r - 76 + m.x" :y="pad.t + 48" text-anchor="middle" class="fill-fez-400" :style="font">M{{ m.m }}</text>
    </g>

    <text :x="pad.l" :y="H - 8" class="fill-fez-400" :style="font">{{ mode === "time" ? "Date (UTC)" : "Depth (km)" }}</text>
    <text
      :x="12"
      :y="(pad.t + H - pad.b) / 2"
      :transform="`rotate(-90 12 ${(pad.t + H - pad.b) / 2})`"
      text-anchor="middle"
      class="fill-fez-400"
      :style="font"
    >Distance along the {{ zoneLabel(zoneName) }} system (km)</text>
  </svg>
</template>

<script setup lang="ts">
import type { ZoneEvent } from "~/composables/useZones";
import { zoneLabel } from "~/composables/useQuakes";

const props = defineProps<{
  events: ZoneEvent[];
  mode: "time" | "depth";
  lengthKm: number;
  segKm: number[];
  zoneName: string;
  tMin?: string | null;
  tMax?: string | null;
  dMax: number;
}>();

const W = 640;
const H = 320;
const pad = { l: 56, r: 16, t: 44, b: 40 };
const font = { fontSize: "10px" };
const titleFont = { fontSize: "11px", fontWeight: 500 };
// Subtitle: the time span (time sections) or the depth range covered (depth sections).
const span = computed(() =>
  props.mode === "time"
    ? `${props.tMin?.slice(0, 10) ?? "–"} to ${props.tMax?.slice(0, 10) ?? "–"}`
    : `hypocentres to ${props.dMax.toFixed(0)} km deep${props.tMax ? `, last event ${props.tMax.slice(0, 10)}` : ""}`
);

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_MS = 86400e3;
const DAY_STEPS = [1, 2, 7, 14, 30, 60, 90, 180];

// Depth buckets mirror the map's DEPTH_STOPS; the Tailwind classes follow the theme.
// Same eight-step ramp as the legend, in 10 km bands (70 km and deeper share the last colour).
const DEPTH_FILLS = ["fill-fm-100", "fill-fm-200", "fill-fm-300", "fill-fm-400", "fill-fm-500", "fill-fm-600", "fill-fm-700", "fill-fm-900"];
const depthBucket = (d: number | null) => {
  const km = d ?? 0;
  return DEPTH_FILLS[Math.min(DEPTH_FILLS.length - 1, Math.max(0, Math.floor(km / 10)))];
};

const ariaLabel = computed(() =>
  props.mode === "time"
    ? `Time section: earthquakes against distance along the ${zoneLabel(props.zoneName)} system`
    : `Depth section: hypocentres against distance along the ${zoneLabel(props.zoneName)} system`
);

const len = computed(() => Math.max(props.lengthKm, 1));
const plotW = computed(() => W - pad.l - pad.r);
const plotH = computed(() => H - pad.t - pad.b);

const xDomain = computed(() => {
  if (props.mode === "time") {
    const min = Date.parse(props.tMin ?? "");
    const max = Date.parse(props.tMax ?? "");
    if (Number.isNaN(min) || Number.isNaN(max)) return { min: 0, max: 1 };
    return { min, max: max > min ? max : min + DAY_MS };
  }
  const max = Math.max(70, Math.ceil(props.dMax / 10) * 10);
  return { min: 0, max };
});

const y = (km: number) => pad.t + (1 - km / len.value) * plotH.value;
const px = (v: number) =>
  pad.l + ((v - xDomain.value.min) / (xDomain.value.max - xDomain.value.min)) * plotW.value;

const kinks = computed(() => props.segKm.filter((k) => k > 1 && k < len.value - 1));

const yTicks = computed(() => {
  const steps = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];
  const step = steps.find((s) => len.value / s <= 6) ?? 1000;
  const out: number[] = [];
  for (let k = 0; k <= len.value; k += step) out.push(k);
  return out;
});

const xTicks = computed(() => {
  const { min, max } = xDomain.value;
  if (props.mode === "depth") {
    const step = [10, 20, 50, 100, 200].find((s) => max / s <= 6) ?? 100;
    const out: { v: number; label: string }[] = [];
    for (let d = 0; d <= max; d += step) out.push({ v: d, label: String(d) });
    return out;
  }
  const spanDays = (max - min) / DAY_MS;
  const step = DAY_STEPS.find((s) => spanDays / s <= 8) ?? 180;
  const out: { v: number; label: string }[] = [];
  const first = Math.ceil(min / DAY_MS) * DAY_MS;
  for (let v = first; v <= max + 1; v += step * DAY_MS) {
    const d = new Date(v);
    const label = `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}${step >= 60 ? ` ${d.getUTCFullYear()}` : ""}`;
    out.push({ v, label });
  }
  return out;
});

const magR = (m: number | null) => Math.max(1.4, Math.min(11, 1.5 * Math.pow(2, (m ?? 2) - 3)));

const points = computed(() =>
  [...props.events]
    .sort((a, b) => (b.m ?? 2) - (a.m ?? 2))
    .map((e) => {
      const d = e.d ?? 0;
      const x = props.mode === "time" ? Date.parse(e.t) : Math.min(d, xDomain.value.max);
      return {
        x,
        xKm: e.x,
        r: magR(e.m),
        fill: depthBucket(e.d),
        tip: `${e.t.slice(0, 16).replace("T", " ")} UTC · M${e.m?.toFixed(1) ?? "?"} · ${e.d != null ? `${e.d.toFixed(1)} km` : "depth unknown"} · ${e.x.toFixed(0)} km along the system`,
      };
    })
);

// Depth ramp in eight steps from the shallow fm-100 to the deep fm-900, labelled every other step.
const DEPTH_LEGEND = [
  "fill-fm-100", "fill-fm-200", "fill-fm-300", "fill-fm-400",
  "fill-fm-500", "fill-fm-600", "fill-fm-700", "fill-fm-900",
].map((fill, i) => ({ fill, label: i === 7 ? "70+" : String(i * 10) }));
const depthLegend = computed(() => DEPTH_LEGEND);

const magLegend = computed(() =>
  [3, 5, 7].map((m, i) => ({ m, r: magR(m), x: i * 30 }))
);
</script>
