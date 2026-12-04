<template>
  <div class="mx-auto max-w-7xl px-gutter py-8">
    <header>
      <h1 class="text-3xl font-bold text-fez-50 sm:text-4xl">News</h1>
      <p class="paragraph mt-2 max-w-2xl text-sm">
        A monthly report for every month the monitor has collected: the totals, the largest events worldwide and in the
        monitored fault zones, active sequences and the zones that were busy.
      </p>
    </header>

    <ul class="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <li v-for="m in months" :key="m.month">
        <NuxtLink
          :to="`/news/${m.month}/`"
          class="block rounded-lg border border-glass p-4 transition-colors hover:border-glass-strong hover:bg-fez-800/50"
        >
          <span class="font-medium text-fez-50">{{ monthLabel(m.month) }} report</span>
          <span class="mt-1 block text-xs tabular-nums text-fez-400">
            {{ m.events.toLocaleString("en-GB") }} events, {{ (m.zone ?? 0).toLocaleString("en-GB") }} in a monitored zone,
            {{ m.significant.toLocaleString("en-GB") }} significant
          </span>
          <span v-if="m.sequences" class="mt-0.5 block text-xs text-fm-300">
            {{ m.sequences }} active {{ m.sequences === 1 ? "sequence" : "sequences" }}
          </span>
          <span v-if="m.largest" class="mt-2 block text-sm text-fez-100">
            Largest: {{ m.largest.headline }}
          </span>
        </NuxtLink>
      </li>
    </ul>

    <p v-if="!months.length" class="mt-6 text-sm text-fez-400">
      No monthly reports yet. They appear once the collector has stored its first month of events.
    </p>
  </div>
</template>

<script setup lang="ts">
import { monthLabel } from "~/composables/useArchive";
import { organization, ORGANIZATION_ID } from "~/data/schema";

const { data: index } = await useNewsIndex();
const months = computed(() => index.value?.months ?? []);

const site = useRuntimeConfig().public.siteUrl;
usePageSeo({
  path: "/news/",
  title: "Monthly earthquake news, worldwide | FEZfm",
  description:
    "Monthly FEZfm earthquake reports: totals, largest events worldwide and in the monitored fault zones, active sequences and busy fault zones for each month.",
});
useJsonLd(() => [
  organization,
  {
    "@type": "ItemList",
    "@id": `${site}/news/#list`,
    name: "FEZfm monthly earthquake reports",
    url: `${site}/news/`,
    publisher: { "@id": ORGANIZATION_ID },
    itemListElement: months.value.map((m, i) => ({
      "@type": "ListItem",
      position: i + 1,
      url: `${site}/news/${m.month}/`,
      name: `Earthquake news for ${monthLabel(m.month)}`,
    })),
  },
]);
</script>
