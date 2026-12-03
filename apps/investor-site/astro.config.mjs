// @ts-check
import { defineConfig } from "astro/config";
import react from "@astrojs/react";

// Sitio 100 % estático: Vercel sirve los archivos de dist/ desde su CDN, sin funciones.
export default defineConfig({
  output: "static",
  site: "https://truckbi-guardian.vercel.app",
  integrations: [react()],
  build: { inlineStylesheets: "auto" },
  vite: {
    build: { chunkSizeWarningLimit: 1200 },
  },
});
