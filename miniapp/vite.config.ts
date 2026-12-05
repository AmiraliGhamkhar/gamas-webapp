import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  base: "/",
  server: {
    host: "0.0.0.0",
    // The sandbox preview reaches the dev server through its own hostname.
    allowedHosts: [".e2b.app", "localhost"],
    proxy: {
      "/api": "http://127.0.0.1:8000",
      // The dev preview page talks to the API through /preview/api so its
      // rewritten calls never collide with the production /api path.
      "/preview/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
      },
    },
  },
});
