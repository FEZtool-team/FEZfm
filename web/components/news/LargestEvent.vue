<template>
  <div class="mt-2">
    <p class="text-lg font-semibold leading-snug text-fez-50">{{ q.headline }}</p>
    <p class="mt-1 text-xs tabular-nums text-fez-400">
      {{ utc(q.t) }} · {{ q.mag != null ? `M${q.mag.toFixed(1)}` : "magnitude unknown" }}{{ q.magType ? ` ${q.magType}` : "" }}
      · depth {{ q.depth != null ? `${q.depth.toFixed(0)} km` : "unknown" }}
    </p>
    <p v-if="q.zone" class="mt-0.5 text-xs text-fm-300">{{ zoneLabel(q.zone) }} fault zone</p>
  </div>
</template>

<script setup lang="ts">
import type { Quake } from "~/composables/useQuakes";

defineProps<{ q: Quake }>();
</script>
