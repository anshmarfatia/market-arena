import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// A relative base lets the same build be served from the root of a
// Vercel deployment and from /market-arena/viewer/ on GitHub Pages.
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 900 },
});
