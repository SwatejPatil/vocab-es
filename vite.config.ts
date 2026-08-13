import { defineConfig } from "vite";
import { VitePWA } from "vite-plugin-pwa";

// GitHub Pages serves a project repo under /<repo>/, so asset URLs need that
// prefix. Override with BASE_PATH=/ when serving from a custom domain or root.
const base = process.env.BASE_PATH ?? "/vocab-es/";

export default defineConfig({
  base,
  build: {
    // The deck is one big JSON in public/; keep the JS bundle small and separate.
    target: "es2020",
  },
  plugins: [
    VitePWA({
      registerType: "autoUpdate",
      includeAssets: ["words.json", "meta.json", "icon.svg"],
      manifest: {
        name: "Spanish Vocab",
        short_name: "Vocab ES",
        description: "Frequency-ranked Spanish vocabulary with FSRS scheduling",
        theme_color: "#1c1917",
        background_color: "#1c1917",
        display: "standalone",
        orientation: "portrait",
        start_url: base,
        scope: base,
        icons: [
          { src: "icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any maskable" },
        ],
      },
      workbox: {
        // Precache everything, deck included, so the very first offline launch
        // has a full deck rather than an empty one.
        globPatterns: ["**/*.{js,css,html,svg,json}"],
        // words.json is ~0.6 MB, over Workbox's 2 MB default but worth stating.
        maximumFileSizeToCacheInBytes: 4 * 1024 * 1024,
      },
    }),
  ],
});
