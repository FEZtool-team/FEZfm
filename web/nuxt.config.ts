import { existsSync, readFileSync } from "node:fs";
import { cp } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

// Served from the root of fezfm.feztool.com. A sub-path build sets NUXT_APP_BASE_URL.
const baseURL = process.env.NUXT_APP_BASE_URL || "/";

// Absolute origin for canonical URLs, Open Graph images, JSON-LD and the sitemap.
const siteUrl = (process.env.NUXT_PUBLIC_SITE_URL || "https://fezfm.feztool.com").replace(/\/$/, "");

// Files written by `fezfm export`. Pages read them while prerendering, so the
// HTML carries real events instead of a loading state.
const dataDir = fileURLToPath(new URL("./public/data", import.meta.url));

// Generated directories with tens of thousands of files (archive cell chunks,
// per-event beachballs). Nitro globs every public file while prerendering and
// spreads the result into a single call, which overflows the stack at this
// scale; they are excluded from the glob and copied into the output by the
// close hook below.
const bulkyDataDirs = ["data/archive/cells", "data/beachballs"];

/** Month routes from the archive index, if the collector has exported one. */
const archiveRoutes = () => {
  try {
    const index = JSON.parse(readFileSync(`${dataDir}/archive/index.json`, "utf8"));
    return index.months.map((m: { month: string }) => `/archive/${m.month}/`);
  } catch {
    return [];
  }
};

/** Month report routes from the news index, if the collector has exported one. */
const newsRoutes = () => {
  try {
    const index = JSON.parse(readFileSync(`${dataDir}/news/index.json`, "utf8"));
    return index.months.map((m: { month: string }) => `/news/${m.month}/`);
  } catch {
    return [];
  }
};

/** Per-zone profile routes from zones.json, if the collector has exported it. */
const zoneRoutes = () => {
  try {
    const zones = JSON.parse(readFileSync(`${dataDir}/zones.json`, "utf8"));
    return zones.zones.map((z: { name: string }) => `/zones/${z.name}/`);
  } catch {
    return [];
  }
};

const siteTitle = "FEZfm: Fault Monitoring";

// Tailwind color scale backed by the RGB-channel CSS variables in main.css.
const scale = (name: string, steps: number[]) =>
  Object.fromEntries(
    steps.map((s) => [s, `rgb(var(--${name}-${s}) / <alpha-value>)`])
  );
const toolSteps = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900];

// Runs before first paint: resolves the saved preference (or the system
// setting) to html[data-theme], so there is no flash of the wrong theme.
// Same storage key as FEZhome, so the choice carries across FEZtool sites.
const themeScript = `(function(){try{var p=localStorage.getItem("fez-theme");var t=p==="light"||p==="dark"?p:(matchMedia("(prefers-color-scheme: light)").matches?"light":"dark");document.documentElement.dataset.theme=t}catch(e){document.documentElement.dataset.theme="dark"}})()`;

// https://nuxt.com/docs/api/configuration/nuxt-config
export default defineNuxtConfig({
  ssr: true,

  app: {
    baseURL,
    head: {
      title: siteTitle,
      htmlAttrs: { lang: "en" },
      // Description, canonical, Open Graph and Twitter tags are set per page (usePageSeo).
      meta: [{ property: "og:site_name", content: "FEZfm" }],
      script: [{ innerHTML: themeScript, tagPosition: "head" }],
      link: [
        { rel: "icon", type: "image/svg+xml", href: `${baseURL}favicon.svg` },
        { rel: "icon", type: "image/x-icon", href: `${baseURL}favicon.ico`, sizes: "32x32" },
        { rel: "apple-touch-icon", href: `${baseURL}apple-touch-icon.png` },
        { rel: "manifest", href: `${baseURL}site.webmanifest` },
        { rel: "alternate", type: "application/atom+xml", title: "FEZfm earthquake feed", href: `${baseURL}data/feed.xml` },
      ],
    },
  },

  runtimeConfig: {
    dataDir,
    public: {
      siteUrl,
      repoUrl: process.env.NUXT_PUBLIC_REPO_URL || "https://github.com/FEZtool-team/FEZfm",
      homeUrl: "https://feztool.com/",
      toolUrl: "https://feztool.com/fezfm/",
      docsUrl: "https://feztool-team.github.io/FEZdocs/",
    },
  },

  experimental: {
    // GitHub Pages serves /archive/ and redirects /archive to it, so link to the slash form.
    defaults: { nuxtLink: { trailingSlash: "append" } },
  },

  css: ["leaflet/dist/leaflet.css", "katex/dist/katex.min.css", "~/assets/css/main.css"],

  devServer: {
    port: 3036,
  },

  modules: [
    "@nuxtjs/tailwindcss",
    "unplugin-icons/nuxt",
    "@nuxtjs/google-fonts",
  ],

  googleFonts: {
    families: {
      Poppins: [300, 400, 500, 600, 700],
    },
    display: "swap",
  },

  tailwindcss: {
    config: {
      theme: {
        extend: {
          fontFamily: {
            sans: ["Poppins", "sans-serif"],
            mono: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
          },
          colors: {
            fez: scale("fez", [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]),
            fm: scale("fm", toolSteps),
            "on-tool": "rgb(var(--on-tool) / <alpha-value>)",
            "map-plate": "rgb(var(--map-plate) / <alpha-value>)",
            "map-ink": "rgb(var(--map-ink) / <alpha-value>)",
            glass: "var(--border-glass)",
            "glass-strong": "var(--border-glass-strong)",
          },
          borderRadius: {
            sm: "var(--radius-sm)",
            md: "var(--radius-md)",
            lg: "var(--radius-lg)",
          },
          spacing: {
            section: "var(--space-section)",
            gutter: "var(--space-gutter)",
          },
          boxShadow: {
            panel: "var(--shadow-panel)",
            "glow-fm": "var(--glow-fm)",
          },
        },
      },
    },
  },

  typescript: {
    shim: false,
  },

  nitro: {
    preset: "github-pages",
    // Glob forms (leading **/) pass through Nitro's include-pattern conversion
    // verbatim; path forms get rebased per asset dir and are dropped here.
    ignore: bulkyDataDirs.map((d) => `**/${d}/**`),
    prerender: {
      crawlLinks: true,
      routes: ["/", "/map/", "/zones/", "/news/", "/stats/", "/archive/", "/downloads/", "/about/", "/sitemap.xml", ...archiveRoutes(), ...newsRoutes(), ...zoneRoutes()],
      // Data files are copied from public/ as-is; the crawler must not treat them as pages.
      // Month pages link to /archive/?month=…, which is the same page as /archive/.
      ignore: ["/data/", "/layers/", "/FEZfm/data/", "/FEZfm/layers/", "/archive/?"],
    },
  },

  hooks: {
    // Nitro copies public/ into the output except the dirs above; they are
    // copied here once prerendering is done.
    close: async (nuxt) => {
      if (nuxt.options.dev) return;
      const root = nuxt.options.rootDir;
      for (const dir of bulkyDataDirs) {
        const src = join(root, "public", dir);
        const dst = join(root, ".output", "public", dir);
        if (!existsSync(src)) continue;
        await cp(src, dst, { recursive: true });
      }
    },
  },

  devtools: { enabled: false },
  compatibilityDate: "2024-11-01",
});
