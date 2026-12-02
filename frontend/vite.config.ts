import { defineConfig } from 'vite';
import type { Plugin } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * MOB-LOW-C/C3: inject a preload tag for the self-hosted latin woff2.
 * The hashed filename is read from the build bundle (never hardcoded),
 * so a stale hash can never ship. No-op in dev (no bundle yet) and if
 * the latin subset is ever absent (warns, build still succeeds).
 */
function fontPreloadPlugin(): Plugin {
  return {
    name: 'sprintflow-font-preload',
    transformIndexHtml(html, ctx) {
      const bundle = ctx?.bundle;
      if (!bundle) return html;
      const latin = Object.keys(bundle).find((name) =>
        /inter-latin-wght-normal-[^/]*\.woff2$/.test(name)
      );
      if (!latin) {
        console.warn('[font-preload] latin woff2 not found in bundle; skipping preload tag');
        return html;
      }
      const tag = `<link rel="preload" href="/${latin}" as="font" type="font/woff2" crossorigin />`;
      return html.replace('</head>', `    ${tag}\n  </head>`);
    }
  };
}

export default defineConfig({
  plugins: [react(), fontPreloadPlugin()],
  build: {
    // MWG-M21: keep the default 500KB per-chunk warning, stated explicitly so
    // a future regression fails loudly in CI logs. The two heavy deps are
    // split into cache-stable chunks: `vendor` (react + react-dom +
    // scheduler, shared by every route incl. login) and `charts` (recharts,
    // loaded only with the lazy DashboardCharts / ReportsView boundaries
    // from M22-M23). Function form (not the object shorthand): the object
    // form matches bare specifiers against resolved ids unreliably and
    // emitted an empty vendor chunk with react hoisted into charts.
    // Trailing slashes keep react-is/react-smooth (recharts-only deps) out
    // of vendor so they follow recharts into the lazy charts chunk.
    // Pre-split the BoardApp chunk was ~591KB; post-split the initial
    // chunks (index + vendor + BoardApp) total well under that (dist sizes
    // recorded in the PR description). The lazy charts chunk intentionally
    // exceeds the warning — it's fetched on dashboard/reports idle, never
    // on login.
    chunkSizeWarningLimit: 500,
    rollupOptions: {
      output: {
        manualChunks(id: string): string | undefined {
          // NOTE: Astryx intentionally shares the entry chunk. Splitting
          // @astryxdesign into its own chunk ALSO splits theme.css into a
          // separate stylesheet that loads BEFORE the @layer order
          // declaration, which per spec pins astryx-theme FIRST (lowest
          // priority) — Tailwind preflight then beats component styles and
          // buttons/inputs render unstyled. Do not re-split without moving
          // the order declaration ahead of every stylesheet (e.g. an
          // inline <style> in index.html).
          if (id.includes('node_modules/recharts')) return 'charts';
          if (
            id.includes('node_modules/react/') ||
            id.includes('node_modules/react-dom/') ||
            id.includes('node_modules/scheduler/')
          ) {
            return 'vendor';
          }
          return undefined;
        }
      }
    }
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    }
  }
});
