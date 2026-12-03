<template>
  <!-- Rendered to a string on the server and in the browser, so the markup matches on hydration. -->
  <span :class="display ? 'block overflow-x-auto py-1 text-center' : 'whitespace-nowrap'" :aria-label="tex" v-html="html" />
</template>

<script setup lang="ts">
import katex from "katex";

// Inline math by default; `display` centres it on its own line (VitePress's $$...$$).
const props = withDefaults(defineProps<{ tex: string; display?: boolean }>(), { display: false });

const html = computed(() =>
  katex.renderToString(props.tex, { displayMode: props.display, throwOnError: false, output: "html" })
);
</script>
