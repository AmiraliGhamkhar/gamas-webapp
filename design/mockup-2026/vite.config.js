import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/",
  server: { host: "0.0.0.0", port: 5199, strictPort: true },
  preview: { host: "0.0.0.0", port: 5199, strictPort: true, allowedHosts: true },
  build: { outDir: "dist", chunkSizeWarningLimit: 1200 },
});
