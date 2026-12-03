<template>
  <svg :viewBox="`0 0 ${W} ${H}`" class="h-auto w-full" role="img" aria-label="Magnitude-frequency distribution">
    <!-- horizontal gridlines at powers of ten -->
    <g v-for="g in grid" :key="g.y">
      <line :x1="pad.l" :y1="g.y" :x2="W - pad.r" :y2="g.y" class="stroke-glass" stroke-width="1" />
      <text :x="pad.l - 6" :y="g.y + 3" text-anchor="end" class="fill-fez-400" :style="font">{{ g.label }}</text>
    </g>

    <!-- magnitude ticks -->
    <g v-for="t in ticks" :key="t.m">
      <line :x1="t.x" :y1="H - pad.b" :x2="t.x" :y2="H - pad.b + 4" class="stroke-glass-strong" stroke-width="1" />
      <text :x="t.x" :y="H - pad.b + 16" text-anchor="middle" class="fill-fez-400" :style="font">{{ t.label }}</text>
    </g>

    <!-- incremental counts -->
    <rect
      v-for="(b, i) in bins"
      :key="`n-${i}`"
      :x="x(b.m) - barW / 2"
      :y="y(Math.max(b.n, BAR_FLOOR))"
      :width="barW"
      :height="Math.max(0, y(BAR_FLOOR) - y(Math.max(b.n, BAR_FLOOR)))"
      class="fill-fez-600"
    />

    <!-- cumulative counts, step line through the bin centres -->
    <polyline :points="cumPts" fill="none" class="stroke-fm-400" stroke-width="1.5" />

    <!-- Mc -->
    <line :x1="x(mc)" :y1="pad.t" :x2="x(mc)" :y2="H - pad.b" class="stroke-fm-300" stroke-width="1" stroke-dasharray="4 3" />
    <text :x="Math.min(x(mc), W - pad.r - 40)" :y="pad.t + 12" class="fill-fm-300" :style="font">Mc = {{ mc }}</text>

    <text :x="pad.l" :y="H - 4" class="fill-fez-400" :style="font">Magnitude</text>
    <text :x="pad.l" :y="10" class="fill-fez-400" :style="font">Count (log scale)</text>

    <g>
      <line :x1="W - pad.r - 70" :y1="pad.t + 6" :x2="W - pad.r - 58" :y2="pad.t + 6" class="stroke-fm-400" stroke-width="1.5" />
      <text :x="W - pad.r - 54" :y="pad.t + 9" class="fill-fez-400" :style="font">cumulative</text>
      <rect :x="W - pad.r - 70" :y="pad.t + 16" width="12" height="8" class="fill-fez-600" />
      <text :x="W - pad.r - 54" :y="pad.t + 23" class="fill-fez-400" :style="font">per bin</text>
    </g>
  </svg>
</template>

<script setup lang="ts">
import type { GrBin } from "~/composables/useStats";

const props = defineProps<{ bins: GrBin[]; mc: number }>();

const W = 640;
const H = 300;
const pad = { l: 46, r: 14, t: 30, b: 34 };
// Bars with a single event still show: the log baseline sits just below 1.
const BAR_FLOOR = 0.5;
const DM = 0.1;

const font = { fontSize: "10px" };

const mStart = computed(() => props.bins[0].m - DM / 2);
const mEnd = computed(() => props.bins[props.bins.length - 1].m + DM / 2);
const yMax = computed(() => {
  const top = Math.max(...props.bins.map((b) => b.cum), 1);
  return Math.pow(10, Math.ceil(Math.log10(top)));
});

const plotW = computed(() => W - pad.l - pad.r);
const plotH = computed(() => H - pad.t - pad.b);

const x = (m: number) => pad.l + ((m - mStart.value) / (mEnd.value - mStart.value)) * plotW.value;
const y = (n: number) => pad.t + (1 - (Math.log10(Math.max(n, BAR_FLOOR)) - Math.log10(BAR_FLOOR)) / (Math.log10(yMax.value) - Math.log10(BAR_FLOOR))) * plotH.value;

const barW = computed(() => Math.max(2, (plotW.value / props.bins.length) * 0.6));

const grid = computed(() => {
  const rows: { y: number; label: string }[] = [];
  for (let v = 1; v <= yMax.value; v *= 10) rows.push({ y: y(v), label: String(v) });
  return rows;
});

const ticks = computed(() => {
  const span = mEnd.value - mStart.value;
  const step = span > 6 ? 1 : 0.5;
  const out: { m: number; x: number; label: string }[] = [];
  for (let m = Math.ceil(mStart.value / step) * step; m <= mEnd.value + 1e-9; m += step) {
    out.push({ m, x: x(m), label: (Math.round(m / step) * step).toFixed(step === 1 ? 0 : 1) });
  }
  return out;
});

const cumPts = computed(() => props.bins.map((b) => `${x(b.m).toFixed(1)},${y(b.cum).toFixed(1)}`).join(" "));
</script>
