import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  clearScreen: false,
  server: {
    port: 5173,
    strictPort: true,
  },
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      injectRegister: "auto",
      workbox: {
        // Precache all local JS/CSS/HTML/SVG/WASM/KaTeX font assets for 100% air-gapped offline use
        globPatterns: ["**/*.{js,css,html,svg,png,woff2,wasm}"],
        runtimeCaching: [],
      },
      manifest: {
        name: "Multi-Writer NextGen Studio",
        short_name: "Multi-Writer",
        description:
          "100% offline, permissive open-source academic & creative writing studio (LaTeX, Typst, ISO-29500 DOCX, Scrivener, Plottr, yWriter 7)",
        theme_color: "#0f172a",
        background_color: "#0f172a",
        display: "standalone",
        orientation: "any",
        start_url: ".",
        scope: ".",
        icons: [
          {
            src: "icons/icon-192.png",
            sizes: "192x192",
            type: "image/png",
            purpose: "any maskable",
          },
          {
            src: "icons/icon-512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "any maskable",
          },
        ],
      },
    }),
  ],
  build: {
    target: ["es2022", "safari15", "chrome105"],
    sourcemap: false,
  },
});
