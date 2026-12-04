<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header>
      <h1 class="text-3xl font-bold text-fez-50 sm:text-4xl">Statistics</h1>
      <p class="paragraph mt-2 max-w-2xl text-sm">
        Statistical seismology on the stored catalogue (worldwide back to 1990): Gutenberg-Richter magnitude-frequency
        fits for the whole world and for the events inside the monitored fault zones, depth cross-sections along each
        zone, modified Omori decay fits for the mainshock-aftershock sequences the Utsu windows found, and ETAS
        aftershock forecasts for the next 1, 7 and 30 days. The methods are described below the figures.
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

      <section class="mt-8" aria-labelledby="sections-title">
        <h2 id="sections-title" class="text-lg font-semibold text-fez-100">Fault-zone depth sections</h2>
        <p class="paragraph mt-1 text-sm">
          Every stored event in a zone, projected onto the zone trace: depth against distance along the trace. Circle
          area follows magnitude and colour follows depth; the dashed lines are trace segment boundaries. This is the
          same section each zone page draws, with every zone in one place.
        </p>
        <div class="mt-3 rounded-lg border border-glass p-4">
          <div class="flex flex-wrap items-center gap-3">
            <label for="section-zone" class="text-xs text-fez-400">Fault zone</label>
            <select id="section-zone" v-model="sectionZone" class="field w-auto rounded-full py-1.5 pr-8" :disabled="!zoneOptions.length">
              <option v-for="z in zoneOptions" :key="z.name" :value="z.name">{{ zoneLabel(z.name) }} ({{ z.n }} events)</option>
            </select>
            <span v-if="currentZone" class="text-xs tabular-nums text-fez-400">
              {{ currentZone.length_km.toLocaleString("en-GB", { maximumFractionDigits: 0 }) }} km trace ·
              largest M{{ currentZone.largest?.toFixed(1) ?? "–" }} · deepest {{ currentZone.d_max.toFixed(0) }} km
            </span>
          </div>
          <ZonesSectionChart
            v-if="currentZone && currentZone.events.length"
            class="mt-3"
            mode="depth"
            :events="currentZone.events"
            :length-km="currentZone.length_km"
            :seg-km="currentZone.seg_km"
            :zone-name="currentZone.name"
            :d-max="currentZone.d_max"
          />
          <p v-else class="mt-3 text-sm text-fez-400">
            {{ zoneOptions.length ? "No stored events in this zone yet." : "No zone profiles have been exported yet." }}
          </p>
        </div>
      </section>

      <section class="mt-8" aria-labelledby="seq-title">
        <h2 id="seq-title" class="text-lg font-semibold text-fez-100">Mainshock-aftershock sequences</h2>
        <p class="paragraph mt-1 text-sm">
          Mainshocks of M {{ MAIN_MIN_MAG }} and above over the last 90 days with at least {{ MIN_AFTERSHOCKS }}
          aftershocks inside the Utsu windows <BaseMath :tex="UTSU_TEX" />, fit with the modified Omori law. Older
          sequences are in the monthly news and archive pages.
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
            <div v-if="s.etas" class="mt-2 rounded-lg border border-glass p-3">
              <p class="text-xs text-fez-400">
                ETAS forecast for this sequence (no background term), expected aftershocks in the next
              </p>
              <div class="mt-1 grid gap-1 text-sm tabular-nums text-fez-100 sm:grid-cols-3">
                <p v-for="h in ['1', '7', '30']" :key="h">
                  {{ h }} day{{ h === "1" ? "" : "s" }}:
                  <span class="font-medium text-fez-50">{{ s.etas[h].n.toFixed(1) }}</span>
                  <span class="text-xs text-fez-400">({{ s.etas[h].lo.toFixed(1) }} to {{ s.etas[h].hi.toFixed(1) }})</span>
                </p>
              </div>
            </div>
            <StatsOmoriChart v-if="s.omori" class="mt-3" :t_hours="s.t_hours" :omori="s.omori" />
            <p v-else class="mt-2 text-sm text-fez-400">Too few aftershocks for a stable Omori fit.</p>
          </div>
        </div>
        <p v-else class="mt-3 text-sm text-fez-400">
          No sequences in the current window: the catalogue so far holds no M {{ MAIN_MIN_MAG }}+ mainshock with
          {{ MIN_AFTERSHOCKS }} or more aftershocks inside its Utsu windows.
        </p>
      </section>

      <section v-if="stats.etas" class="mt-8" aria-labelledby="etas-title">
        <h2 id="etas-title" class="text-lg font-semibold text-fez-100">ETAS forecast</h2>
        <p class="paragraph mt-1 text-sm">
          The temporal ETAS model (Ogata 1988) fit to the whole stored catalogue at and above
          M{{ stats.etas.m0.toFixed(1) }}, with its expected number of events worldwide over the next 1, 7 and 30
          days. The expectation is a global average rate: it is not a prediction for any one place, and it rests on
          the assumption that the last {{ stats.etas.fit_days.toLocaleString("en-GB", { maximumFractionDigits: 0 }) }}
          days of activity repeat at the same rate.
        </p>
        <div class="mt-3 grid gap-3 lg:grid-cols-2">
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Fitted model</h3>
            <div class="mt-2 grid gap-1 text-sm tabular-nums text-fez-100">
              <p>
                <BaseMath tex="\mu" /> = <span class="font-medium text-fez-50">{{ stats.etas.params.mu.toFixed(2) }}</span>
                ± {{ stats.etas.se.mu?.toFixed(2) ?? "–" }} events/day (background)
              </p>
              <p>
                <BaseMath tex="K" /> = <span class="font-medium text-fez-50">{{ stats.etas.params.k.toFixed(3) }}</span>
                ± {{ stats.etas.se.k?.toFixed(3) ?? "–" }} events/day (productivity)
              </p>
              <p class="text-xs text-fez-400">
                <BaseMath tex="\alpha" />, <BaseMath tex="c" /> and <BaseMath tex="p" /> held at
                {{ stats.etas.fixed.alpha }}, {{ stats.etas.fixed.c }} days and {{ stats.etas.fixed.p }}: the
                {{ stats.etas.fit_days.toLocaleString("en-GB", { maximumFractionDigits: 0 }) }}-day window cannot
                separate the background rate from long-memory triggering, so only <BaseMath tex="\mu" /> and
                <BaseMath tex="K" /> are fitted.
              </p>
            </div>
            <p v-if="stats.etas.note" class="mt-2 text-xs text-fm-300">{{ stats.etas.note }}</p>
          </div>
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">
              Expected events worldwide, M{{ stats.etas.m0.toFixed(1) }} and above
            </h3>
            <dl class="mt-2 grid grid-cols-3 gap-3 text-center">
              <div v-for="h in ['1', '7', '30']" :key="h">
                <dt class="text-xs text-fez-400">{{ h === "1" ? "next day" : `next ${h} days` }}</dt>
                <dd class="mt-1 text-2xl font-semibold tabular-nums text-fez-50">
                  {{ stats.etas.forecast[h].n.toFixed(0) }}
                </dd>
                <dd class="text-xs tabular-nums text-fez-400">
                  95%: {{ stats.etas.forecast[h].lo.toFixed(0) }} to {{ stats.etas.forecast[h].hi.toFixed(0) }}
                </dd>
              </div>
            </dl>
          </div>
        </div>
      </section>

      <section class="mt-8" aria-labelledby="methods-title">
        <h2 id="methods-title" class="text-lg font-semibold text-fez-100">Methods</h2>
        <div class="mt-3 grid gap-3 lg:grid-cols-2">
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Gutenberg-Richter</h3>
            <p class="mt-2 text-sm text-fez-100">
              The number of events above magnitude <BaseMath tex="M" /> follows
              <BaseMath tex="\log_{10} N = a - bM" /> above <BaseMath tex="M_c" />, with magnitudes binned in
              steps of <BaseMath tex="\Delta m = 0.1" />. The b-value is the Aki (1965) maximum-likelihood
              estimate with the Utsu binning correction,
            </p>
            <BaseMath display tex="b = \frac{\log_{10} e}{\bar{m} - \left(M_c - \Delta m/2\right)}" />
            <p class="mt-2 text-sm text-fez-100">
              with its standard error after Shi &amp; Bolt (1982),
            </p>
            <BaseMath display tex="\sigma_b = 2.30\ b^2 \sqrt{\frac{1}{n(n-1)} \sum_{i=1}^{n} \left(m_i - \bar{m}\right)^2}" />
            <p class="mt-2 text-sm text-fez-100">
              and the a-value <BaseMath tex="a = \log_{10} n + b\left(M_c - \Delta m/2\right)" /> counts the
              events above <BaseMath tex="M_c" />; its annual rate is
              <BaseMath tex="a_{\mathrm{annual}} = a - \log_{10}(\text{window in years})" />.
              <BaseMath tex="M_c" /> is the lowest magnitude whose predicted distribution reproduces at least 90% of
              the observed counts (goodness of fit, Wiemer &amp; Wyss 2000), falling back to maximum curvature.
            </p>
          </div>
          <div class="rounded-lg border border-glass p-4">
            <h3 class="text-sm text-fez-400">Modified Omori law</h3>
            <p class="mt-2 text-sm text-fez-100">
              Aftershocks are selected inside the Utsu (1961) windows around each mainshock of magnitude
              <BaseMath tex="M" />,
            </p>
            <BaseMath display :tex="UTSU_TEX" />
            <p class="mt-2 text-sm text-fez-100">
              and the aftershock rate <BaseMath tex="n(t)" /> is fit by the modified Omori law with the Ogata
              (1983) profile log-likelihood, with <BaseMath tex="K" /> profiled out:
            </p>
            <BaseMath display tex="n(t) = \frac{K}{\left(t + c\right)^{p}}" />
            <p class="mt-2 text-sm text-fez-100">
              Integrating gives the cumulative count
              <BaseMath tex="\Lambda(T) = \dfrac{K}{1-p}\left[\left(T + c\right)^{1-p} - c^{1-p}\right]" />.
              The standard error of <BaseMath tex="p" /> is closed form from the observed Fisher information,
            </p>
            <BaseMath display tex="\sigma_p = \left[\ n \cdot \mathrm{Var}_p\!\left(\ln(t + c)\right) \right]^{-1/2}" />
            <p class="mt-2 text-sm text-fez-100">A fit needs at least 10 aftershocks.</p>
          </div>
          <div class="rounded-lg border border-glass p-4 lg:col-span-2">
            <h3 class="text-sm text-fez-400">ETAS model</h3>
            <p class="mt-2 text-sm text-fez-100">
              The conditional intensity of the temporal ETAS model (Ogata 1988) at time
              <BaseMath tex="t" />, given the history <BaseMath tex="H_t" />, is
            </p>
            <BaseMath
              display
              tex="\lambda(t \mid H_t) = \mu + \sum_{i:\ t_i < t} K\ e^{\alpha (M_i - M_0)} \left(t - t_i + c\right)^{-p}"
            />
            <p class="mt-2 text-sm text-fez-100">
              with the background rate <BaseMath tex="\mu" />, the productivity <BaseMath tex="K" /> of a trigger of
              magnitude <BaseMath tex="M_i" /> above the reference <BaseMath tex="M_0 = 4.0" />, and the Omori-Utsu
              decay <BaseMath tex="(t - t_i + c)^{-p}" />. The log-likelihood is maximised with L-BFGS-B using closed
              form gradients over the last 45 days of targets, with every earlier stored event as a trigger. Because
              a short catalogue window cannot resolve the background rate against long-memory triggering,
              <BaseMath tex="\alpha" />, <BaseMath tex="c" /> and <BaseMath tex="p" /> are held at the standard global
              values 1.0, 0.01 days and 1.1, and only <BaseMath tex="\mu" /> and <BaseMath tex="K" /> are fitted.
              Standard errors come from the observed Fisher information; the 95% forecast intervals use the delta
              method with the fitted parameter covariance. A sequence forecast sets
              <BaseMath tex="\mu = 0" /> and conditions on that sequence's own events.
            </p>
            <p class="mt-2 text-sm text-fez-100">Reference: Ogata (1988) J. Amer. Statist. Assoc. 83, 9.</p>
          </div>
        </div>
        <p class="paragraph mt-4 max-w-3xl text-xs">
          References: Aki (1965) Bull. Earthquake Res. Inst. 43, 237; Utsu (1965) Geophys. Bull. Hokkaido Univ. 13, 99;
          Shi &amp; Bolt (1982) Bull. Seismol. Soc. Am. 72, 1677; Wiemer &amp; Wyss (2000) Bull. Seismol. Soc. Am. 90,
          859; Ogata (1983) J. Phys. Earth 31, 115; Utsu (1961) Geophys. Mag. 30, 521; Ogata (1988) J. Amer. Statist.
          Assoc. 83, 9.
        </p>
      </section>
    </template>

    <p v-else-if="error" class="mt-6 text-sm text-fez-400">The statistics could not be loaded ({{ error }}).</p>
    <p v-else class="mt-6 text-sm text-fez-400">No statistics yet.</p>
  </div>
</template>

<script setup lang="ts">
import { mcMethodLabel } from "~/composables/useStats";
import { zoneLabel } from "~/composables/useQuakes";
import { organization, ORGANIZATION_ID } from "~/data/schema";

const MAIN_MIN_MAG = 4.5;
const MIN_AFTERSHOCKS = 5;

const route = useRoute();
const { data: stats, error } = await useStats();
const { data: zones } = await useZones();

// Utsu (1961) search windows: distance R km and duration T days around a mainshock of magnitude M.
const UTSU_TEX = String.raw`R = 10^{0.5M - 1.8}\ \mathrm{km}, \qquad T = 10^{0.17 + 0.32M}\ \mathrm{days}`;

// Zones with events first (most events), then the quiet ones alphabetically.
const zoneOptions = computed(() =>
  [...(zones.value?.zones ?? [])].sort((a, b) => b.n - a.n || a.name.localeCompare(b.name))
);
const sectionZone = ref("");
const currentZone = computed(() => zoneOptions.value.find((z) => z.name === sectionZone.value));
watchEffect(() => {
  // On first load, and whenever the chosen zone is absent from a new export, start with the busiest zone.
  if (!currentZone.value && zoneOptions.value.length) sectionZone.value = zoneOptions.value[0].name;
});

const overview = computed(() => {
  const s = stats.value;
  if (!s) return [];
  return [
    { label: "Stored events", value: s.n.toLocaleString("en-GB") },
    { label: "Catalogue window", value: `${s.window_days.toLocaleString("en-GB")} days` },
    { label: "In a monitored zone", value: (s.zones?.n ?? 0).toLocaleString("en-GB") },
    { label: "Worldwide", value: s.world.n.toLocaleString("en-GB") },
  ];
});

const fits = computed(() => {
  const s = stats.value;
  if (!s) return [];
  return [
    { title: "Monitored fault zones", fit: s.zones?.gr ?? null },
    { title: "Worldwide (M4.5+ since 1990)", fit: s.world.gr },
  ];
});

usePageSeo({
  path: "/stats/",
  title: "Earthquake statistics: Gutenberg-Richter, Omori, ETAS and depth sections | FEZfm",
  description:
    "Statistical seismology on the FEZfm catalogue: b-values above Mc, magnitude-frequency curves worldwide and for the monitored fault zones, depth cross-sections along each zone, modified Omori fits for mainshock-aftershock sequences, and ETAS aftershock forecasts for the next 1, 7 and 30 days.",
});
const site = useRuntimeConfig().public.siteUrl;
useJsonLd(() => [
  organization,
  {
    "@type": "Dataset",
    "@id": `${site}/stats/#dataset`,
    name: "FEZfm earthquake statistics",
    description:
      "Gutenberg-Richter magnitude-frequency fits, fault-zone depth cross-sections, modified Omori decay fits and ETAS aftershock forecasts computed from the FEZfm earthquake catalogue.",
    url: `${site}/stats/`,
    publisher: { "@id": ORGANIZATION_ID },
    isBasedOn: { "@id": `${site}/downloads/#dataset` },
  },
]);
</script>
