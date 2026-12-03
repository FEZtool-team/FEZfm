<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header>
      <h1 class="text-3xl font-bold text-fez-50 sm:text-4xl">Statistics</h1>
      <p class="paragraph mt-2 max-w-2xl text-sm">
        Statistical seismology on the stored catalogue: Gutenberg-Richter magnitude-frequency fits for the Iran region
        and the rest of the world, and modified Omori decay fits for the mainshock-aftershock sequences the Utsu
        windows found. The methods are described below the figures.
      </p>
    </header>

    <dl v-if="stats" class="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
      <div v-for="s in overview" :key="s.label" class="rounded-lg border border-glass p-4">
        <dt class="text-xs text-fez-400">{{ s.label }}</dt>
        <dd class="mt-1 text-2xl font-semibold tabular-nums text-fez-50">{{ s.value }}</dd>
      </div>
    </dl>

    <template v-if="stats">
      <section class="mt-8" aria-labelledby="fmd-title">
        <h2 id="fmd-title" class="text-lg font-semibold text-fez-100">Magnitude-frequency distribution</h2>
        <p class="paragraph mt-1 text-sm">
          Incremental counts per 0.1 magnitude bin and the cumulative curve, with the Aki (1965) maximum-likelihood
          b-value above the completeness magnitude Mc.
        </p>
        <div class="mt-3 grid gap-3 lg:grid-cols-2">
          <div v-for="f in fits" :key="f.title" class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">{{ f.title }}</h3>
            <div v-if="f.fit" class="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-sm tabular-nums sm:grid-cols-3">
              <p class="text-fez-100">b = <span class="font-medium text-fez-50">{{ f.fit.b }}</span> ± {{ f.fit.sb }}</p>
              <p class="text-fez-100">a = <span class="font-medium text-fez-50">{{ f.fit.a }}</span><span v-if="f.fit.a_annual != null"> ({{ f.fit.a_annual }}/yr)</span></p>
              <p class="text-fez-100">Mc = <span class="font-medium text-fez-50">{{ f.fit.mc }}</span></p>
              <p class="text-xs text-fez-400">Shi &amp; Bolt (1982) sigma_b</p>
              <p class="text-xs text-fez-400">count above Mc</p>
              <p class="text-xs text-fez-400">{{ mcMethodLabel(f.fit.mc_method) }}</p>
              <p class="col-span-2 text-xs text-fez-400 sm:col-span-3">
                {{ f.fit.n }} events, M {{ f.fit.mmin }} to {{ f.fit.mmax }}
              </p>
            </div>
            <template v-if="f.fit">
              <StatsFmdChart class="mt-3" :bins="f.fit.bins" :mc="f.fit.mc" />
              <p v-if="f.fit.note" class="mt-2 text-xs text-fm-300">{{ f.fit.note }}</p>
            </template>
            <p v-else class="mt-2 text-sm text-fez-400">Not enough events for a fit yet.</p>
          </div>
        </div>
      </section>

      <section class="mt-8" aria-labelledby="seq-title">
        <h2 id="seq-title" class="text-lg font-semibold text-fez-100">Mainshock-aftershock sequences</h2>
        <p class="paragraph mt-1 text-sm">
          Mainshocks of M {{ MAIN_MIN_MAG }} and above with at least {{ MIN_AFTERSHOCKS }} aftershocks inside the Utsu
          windows R = 10^(0.5M − 1.8) km and T = 10^(0.17 + 0.32M) days, fit with the modified Omori law.
        </p>
        <div v-if="stats.sequences.length" class="mt-3 grid gap-3">
          <div v-for="s in stats.sequences" :key="s.id" class="rounded-lg border border-glass p-4">
            <p class="font-medium text-fez-50">M{{ s.mag.toFixed(1) }} earthquake, {{ s.place || "unnamed location" }}</p>
            <p class="mt-1 text-xs tabular-nums text-fez-400">
              {{ utc(s.t) }} · {{ s.n }} aftershocks within {{ s.r_km }} km over {{ s.t_days }} days, M{{ s.floor }} and above
            </p>
            <div v-if="s.omori" class="mt-2 grid gap-1 text-sm tabular-nums text-fez-100 sm:grid-cols-2">
              <p>p = <span class="font-medium text-fez-50">{{ s.omori.p }}</span> ± {{ s.omori.sp }}</p>
              <p>c = <span class="font-medium text-fez-50">{{ s.omori.c }}</span> days</p>
              <p>K = <span class="font-medium text-fez-50">{{ s.omori.k }}</span> events/day</p>
              <p class="text-xs text-fez-400">profile-likelihood MLE (Ogata 1983), sigma_p from the observed Fisher information</p>
            </div>
            <p v-if="s.omori?.note" class="mt-1 text-xs text-fm-300">{{ s.omori.note }}</p>
            <StatsOmoriChart v-if="s.omori" class="mt-3" :t_hours="s.t_hours" :omori="s.omori" />
            <p v-else class="mt-2 text-sm text-fez-400">Too few aftershocks for a stable Omori fit.</p>
          </div>
        </div>
        <p v-else class="mt-3 text-sm text-fez-400">
          No sequences in the current window: the catalogue so far holds no M {{ MAIN_MIN_MAG }}+ mainshock with
          {{ MIN_AFTERSHOCKS }} or more aftershocks inside its Utsu windows.
        </p>
      </section>

      <section class="mt-8" aria-labelledby="methods-title">
        <h2 id="methods-title" class="text-lg font-semibold text-fez-100">Methods</h2>
        <div class="mt-3 grid gap-3 lg:grid-cols-2">
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Gutenberg-Richter</h3>
            <p class="mt-2 text-sm text-fez-100">
              log10 N = a − bM above Mc, with magnitudes in bins of width Δm = 0.1. b is the Aki (1965)
              maximum-likelihood estimate with the Utsu binning correction,
            </p>
            <p class="mt-2 text-center text-sm text-fez-50">b = log10(e) ⁄ (m̄ − (Mc − Δm⁄2))</p>
            <p class="mt-2 text-sm text-fez-100">
              and sigma_b follows Shi &amp; Bolt (1982),
            </p>
            <p class="mt-2 text-center text-sm text-fez-50">
              sigma_b = 2.30 b² √( Σ (mᵢ − m̄)² ⁄ (n (n − 1)) )
            </p>
            <p class="mt-2 text-sm text-fez-100">
              a = log10 n + b (Mc − Δm⁄2) counts the events above Mc; a_annual normalises it to one year. Mc is the
              lowest magnitude whose predicted distribution reproduces at least 90% of the observed counts (goodness
              of fit, Wiemer &amp; Wyss 2000), falling back to maximum curvature.
            </p>
          </div>
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Modified Omori law</h3>
            <p class="mt-2 text-sm text-fez-100">
              Aftershocks are selected inside the Utsu (1961) windows
            </p>
            <p class="mt-2 text-center text-sm text-fez-50">
              R = 10^(0.5M − 1.8) km, &nbsp; T = 10^(0.17 + 0.32M) days
            </p>
            <p class="mt-2 text-sm text-fez-100">
              and the rate n(t) = K ⁄ (t + c)^p is fit by the Ogata (1983) profile log-likelihood, with K profiled
              out. The cumulative count is
            </p>
            <p class="mt-2 text-center text-sm text-fez-50">
              Λ(T) = K [ (T + c)^(1 − p) − c^(1 − p) ] ⁄ (1 − p)
            </p>
            <p class="mt-2 text-sm text-fez-100">
              The standard error of p is closed form from the observed Fisher information,
              sigma_p = 1 ⁄ √( n Var[ln(t + c)] ), and the fit needs at least 10 aftershocks.
            </p>
          </div>
        </div>
        <p class="paragraph mt-4 max-w-3xl text-xs">
          References: Aki (1965) Bull. Earthquake Res. Inst. 43, 237; Utsu (1965) Geophys. Bull. Hokkaido Univ. 13, 99;
          Shi &amp; Bolt (1982) Bull. Seismol. Soc. Am. 72, 1677; Wiemer &amp; Wyss (2000) Bull. Seismol. Soc. Am. 90,
          859; Ogata (1983) J. Phys. Earth 31, 115; Utsu (1961) Geophys. Mag. 30, 521.
        </p>
      </section>
    </template>

    <p v-else-if="error" class="mt-6 text-sm text-fez-400">The statistics could not be loaded ({{ error }}).</p>
    <p v-else class="mt-6 text-sm text-fez-400">No statistics yet.</p>
  </div>
</template>

<script setup lang="ts">
import { mcMethodLabel } from "~/composables/useStats";
import { organization, ORGANIZATION_ID } from "~/data/schema";

const MAIN_MIN_MAG = 4.5;
const MIN_AFTERSHOCKS = 5;

const route = useRoute();
const { data: stats, error } = await useStats();

const overview = computed(() => {
  const s = stats.value;
  if (!s) return [];
  return [
    { label: "Stored events", value: s.n.toLocaleString("en-GB") },
    { label: "Catalogue window", value: `${s.window_days.toLocaleString("en-GB")} days` },
    { label: "In the Iran region", value: s.region.n.toLocaleString("en-GB") },
    { label: "Worldwide", value: s.world.n.toLocaleString("en-GB") },
  ];
});

const fits = computed(() => {
  const s = stats.value;
  if (!s) return [];
  return [
    { title: "Iran and adjacent areas", fit: s.region.gr },
    { title: `Worldwide (collection floor M${s.world.collection_floor})`, fit: s.world.gr },
  ];
});

usePageSeo({
  path: "/stats/",
  title: "Earthquake statistics: Gutenberg-Richter and Omori fits | FEZfm",
  description:
    "Statistical seismology on the FEZfm catalogue: b-values above Mc, magnitude-frequency curves for Iran and worldwide, and modified Omori fits for mainshock-aftershock sequences.",
});
const site = useRuntimeConfig().public.siteUrl;
useJsonLd(() => [
  organization,
  {
    "@type": "Dataset",
    "@id": `${site}/stats/#dataset`,
    name: "FEZfm earthquake statistics",
    description:
      "Gutenberg-Richter magnitude-frequency fits and modified Omori decay fits computed from the FEZfm earthquake catalogue.",
    url: `${site}/stats/`,
    publisher: { "@id": ORGANIZATION_ID },
    isBasedOn: { "@id": `${site}/downloads/#dataset` },
  },
]);
</script>
