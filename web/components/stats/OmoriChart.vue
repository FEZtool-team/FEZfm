<template>
  <svg :viewBox="`0 0 ${W} ${H}`" class="h-auto w-full" role="img" aria-label="Aftershock decay and Omori fit">
    <g v-for="g in grid" :key="g.y">
      <line :x1="pad.l" :y1="g.y" :x2="W - pad.r" :y2="g.y" class="stroke-glass" stroke-width="1" />
      <text :x="pad.l - 6" :y="g.y + 3" text-anchor="end" class="fill-fez-400" :style="font">{{ g.label }}</text>
    </g>

    <g v-for="t in ticks" :key="t.t">
      <line :x1="t.x" :y1="H - pad.b" :x2="t.x" :y2="H - pad.b + 4" class="stroke-glass-strong" stroke-width="1" />
      <text :x="t.x" :y="H - pad.b + 16" text-anchor="middle" class="fill-fez-400" :style="font">{{ t.label }}</text>
    </g>

    <!-- empirical cumulative count -->
    <path :d="stepPts" fill="none" class="stroke-fez-300" stroke-width="1.5" />

    <!-- fitted Omori rate -->
    <path :d="fitPts" fill="none" class="stroke-fm-400" stroke-width="1.5" stroke-dasharray="5 3" />

    <text :x="pad.l" :y="H - 4" class="fill-fez-400" :style="font">Days after mainshock</text>
    <text :x="pad.l" :y="10" class="fill-fez-400" :style="font">Cumulative aftershocks</text>

    <g>
      <line :x1="W - pad.r - 110" :y1="pad.t + 6" :x2="W - pad.r - 98" :y2="pad.t + 6" class="stroke-fez-300" stroke-width="1.5" />
      <text :x="W - pad.r - 94" :y="pad.t + 9" class="fill-fez-400" :style="font">observed</text>
      <line :x1="W - pad.r - 110" :y1="pad.t + 18" :x2="W - pad.r - 98" :y2="pad.t + 18" class="stroke-fm-400" stroke-width="1.5" stroke-dasharray="5 3" />
      <text :x="W - pad.r - 94" :y="pad.t + 21" class="fill-fez-400" :style="font">Omori fit</text>
    </g>
  </svg>
</template>

<script setup lang="ts">
import type { OmoriFit } from "~/composables/useStats";

const props = defineProps<{ t_hours: number[]; omori: OmoriFit }>();

const W = 640;
const H = 260;
const pad = { l: 46, r: 14, t: 28, b: 34 };
const font = { fontSize: "10px" };

const T = computed(() => props.omori.t_days);
const n = computed(() => props.omori.n);

const plotW = computed(() => W - pad.l - pad.r);
const plotH = computed(() => H - pad.t - pad.b);

const x = (t: number) => pad.l + (Math.min(t, T.value) / T.value) * plotW.value;
const y = (c: number) => pad.t + (1 - c / n.value) * plotH.value;

const grid = computed(() => {
  const step = n.value <= 20 ? 5 : n.value <= 100 ? 20 : n.value <= 500 ? 100 : 200;
  const rows: { y: number; label: string }[] = [];
  for (let c = step; c < n.value; c += step) rows.push({ y: y(c), label: String(c) });
  return rows;
});

const ticks = computed(() => {
  const step = T.value > 60 ? 30 : T.value > 14 ? 7 : T.value > 4 ? 2 : T.value > 1.5 ? 1 : T.value > 0.6 ? 0.5 : 0.25;
  const out: { t: number; x: number; label: string }[] = [];
  for (let t = 0; t <= T.value + 1e-9; t += step) {
    out.push({ t, x: x(t), label: Number(t.toFixed(2)).toString() });
  }
  return out;
});

// Staircase of the observed cumulative count, one step per aftershock.
const stepPts = computed(() => {
  const ts = props.t_hours.map((h) => h / 24).filter((t) => t <= T.value).sort((a, b) => a - b);
  let d = `M ${pad.l} ${y(0)}`;
  for (let i = 0; i < ts.length; i++) {
    d += ` L ${x(ts[i])} ${y(i)} L ${x(ts[i])} ${y(i + 1)}`;
  }
  d += ` L ${W - pad.r} ${y(Math.min(ts.length, n.value))}`;
  return d;
});

// Integrated Omori rate: Lambda(t) = k [ (t+c)^(1-p) - c^(1-p) ] / (1-p), p != 1.
const lambda1 = (t: number) => {
  const { p, c } = props.omori;
  if (Math.abs(p - 1) < 1e-9) return Math.log((t + c) / c);
  return ((t + c) ** (1 - p) - c ** (1 - p)) / (1 - p);
};

const fitPts = computed(() => {
  const { k } = props.omori;
  const pts: string[] = [];
  const t0 = Math.max(1e-4, T.value / 2000);
  for (let i = 0; i <= 120; i++) {
    const t = t0 * (T.value / t0) ** (i / 120);
    pts.push(`${x(t).toFixed(1)},${y(Math.min(k * lambda1(t), n.value * 1.05)).toFixed(1)}`);
  }
  return `M ${pts.join(" L ")}`;
});
</script>
