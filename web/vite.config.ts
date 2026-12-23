import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/**
 * Link previews (Telegram, X, WhatsApp) only read absolute og:image URLs.
 * Set GAMAS_PUBLIC_ORIGIN (e.g. https://gamas.example) at build time and the
 * relative "/og-image.jpg" in index.html becomes absolute; without it the
 * relative path is kept so local and preview builds still work.
 */
function absoluteSocialImage(): Plugin {
  const origin = (process.env.GAMAS_PUBLIC_ORIGIN ?? "").trim().replace(/\/+$/, "");
  return {
    name: "gamas-absolute-social-image",
    transformIndexHtml(html) {
      if (!/^https?:\/\/[^\s"'<>]+$/.test(origin)) return html;
      return html.replace(/content="\/og-image\.jpg"/g, `content="${origin}/og-image.jpg"`);
    },
  };
}

export default defineConfig({
  plugins: [react(), absoluteSocialImage()],
  base: "/",
  build: {
    // The production CSP allows no data: scripts or fonts, so never inline them.
    assetsInlineLimit: (file) => (/\.(worklet\.js|woff2?)$/.test(file) ? false : undefined),
    rollupOptions: {
      output: {
        manualChunks: {
          // The framework moves far slower than route code; splitting it lets
          // deploys ship app changes without re-downloading React.
          "react-vendor": ["react", "react-dom", "react-router-dom"],
        },
      },
    },
  },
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
  preview: {
    host: "0.0.0.0",
    allowedHosts: [".e2b.app", "localhost"],
  },
});
