/// <reference types="vitest/config" />
import type { IncomingMessage } from 'http';
import path from 'path';
import { defineConfig, type ProxyOptions } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';

// jarvis gui sets the proxy target without exposing an absolute API URL to the
// browser, so requests stay on Vite's origin even on a custom frontend port.
const apiTarget = process.env.OPENJARVIS_VITE_PROXY_TARGET
  || process.env.VITE_API_URL
  || 'http://localhost:8000';

// The dashboard is served by Vite itself, so its API calls are same-origin and
// need no CORS. They reach the API without their Origin header, so the API
// treats them like any other local client whatever port Vite runs on. Every
// other page keeps its Origin, and the API refuses its WebSockets and writes.
const LOOPBACK_HOST = /^(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i;

function fromDashboard(req: IncomingMessage): boolean {
  const { origin, host } = req.headers;
  // Vite checks the Host of HTTP requests but not of proxied WebSocket
  // upgrades, so a DNS-rebinding page must be ruled out here too.
  return (
    typeof origin === 'string'
    && typeof host === 'string'
    && LOOPBACK_HOST.test(host)
    && origin.toLowerCase() === `http://${host.toLowerCase()}`
  );
}

const apiProxy: ProxyOptions = {
  target: apiTarget,
  changeOrigin: true,
  configure(proxy) {
    proxy.on('proxyReq', (proxyReq, req) => {
      if (fromDashboard(req)) proxyReq.removeHeader('origin');
    });
    proxy.on('proxyReqWs', (proxyReq, req) => {
      if (fromDashboard(req)) proxyReq.removeHeader('origin');
    });
  },
};

export default defineConfig({
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: {
        name: 'Koi-Jarvis',
        short_name: 'Jarvis',
        description: 'On-device AI assistant',
        theme_color: '#161618',
        background_color: '#161618',
        display: 'standalone',
        icons: [
          { src: 'pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg}'],
        navigateFallbackDenylist: [
          /^\/v1\//, /^\/api\//, /^\/health/, /^\/savings/, /^\/comparison/,
          /^\/docs/, /^\/redoc/, /^\/openapi\.json/,
        ],
      },
    }),
  ],
  build: {
    outDir: '../src/openjarvis/server/static',
    emptyOutDir: true,
    // Preserve the Vite 6 browser baseline.
    target: ['es2020', 'edge88', 'firefox78', 'chrome87', 'safari14'],
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'react', test: /node_modules[\\/](react|react-dom)[\\/]/ },
            {
              name: 'markdown',
              test: /node_modules[\\/](react-markdown|rehype-highlight|remark-gfm)[\\/]/,
            },
            { name: 'charts', test: /node_modules[\\/]recharts[\\/]/ },
            { name: 'router', test: /node_modules[\\/]react-router[\\/]/ },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
    // No CORS: only the dashboard, a same-origin page, uses this server. By
    // default Vite would let any http://localhost:<port> page call the proxy.
    cors: false,
    proxy: {
      // ws: true is required for the /v1/agents/events WebSocket. Without it
      // Vite proxies the HTTP request but not the upgrade, so the socket never
      // opens — no error, no close event, just silence — and every live agent
      // view sits empty in dev while working in a production build.
      '/v1': { ...apiProxy, ws: true },
      '/health': apiProxy,
      '/api': apiProxy,
    },
  },
  test: {
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      reporter: ['text-summary'],
      reportsDirectory: 'node_modules/.cache/coverage',
      // Floors at the measured coverage; raise them as tests are added.
      thresholds: { statements: 18, branches: 17, functions: 15, lines: 18 },
    },
  },
});
