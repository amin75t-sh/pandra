import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      // Students shouldn't have to act on a "new version" prompt to get a fix;
      // the worker takes over on the next navigation instead.
      registerType: 'autoUpdate',
      manifest: {
        id: '/',
        name: 'همدرس — دستیار آموزشی',
        short_name: 'همدرس',
        description: 'هر روز چند دقیقه تمرین، پیشرفت واقعی در درس‌ها.',
        lang: 'fa',
        dir: 'rtl',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        orientation: 'portrait',
        // Matches index.css `body` so the splash doesn't flash a different
        // color than the app it hands off to; theme is tokens.ts `primary1`.
        background_color: '#F9F9F9',
        theme_color: '#143A34',
        icons: [
          { src: '/pwa-64x64.png', sizes: '64x64', type: 'image/png' },
          { src: '/pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: '/pwa-512x512.png', sizes: '512x512', type: 'image/png' },
          {
            src: '/maskable-icon-512x512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'maskable',
          },
        ],
      },
      // Launcher icons are read by the OS at install time, not by the app, so
      // precaching them only pays to store artwork nothing ever requests. Left
      // on (the default) they'd also land in the precache twice, since
      // globPatterns already sweeps every png in dist.
      includeManifestIcons: false,
      workbox: {
        // Workbox's default patterns omit woff2 and webp, which here means the
        // Persian UI would drop to a system font and lose its mascots offline.
        globPatterns: ['**/*.{js,css,html,svg,png,webp,woff2}'],
        // coin-icon.svg and panda-white.svg are Figma exports that wrap a
        // 1024px PNG in a 24px <svg>, so they weigh 2.3MB and 1.9MB. Nothing
        // imports either one (the coin glyph the app actually renders is
        // src/assets/panda-coin.png), and precaching them would push 4.2MB of
        // unused artwork onto every first load — coin-icon.svg also trips
        // Workbox's 2 MiB per-file ceiling and fails the build outright.
        globIgnores: [
          'pwa-*.png',
          'maskable-icon-*.png',
          'apple-touch-icon-*.png',
          'coin-icon.svg',
          'panda-white.svg',
        ],
        navigateFallback: 'index.html',
        // The bundle ships with VITE_API_BASE="" so every call is same-origin
        // /api/... . Without this the navigation fallback answers those
        // requests with the app shell instead of letting nginx proxy them.
        // /.well-known/ is here for the same reason: the TWA's assetlinks.json
        // must come back as JSON, and a navigation to it inside the app would
        // otherwise be answered from the precached shell.
        navigateFallbackDenylist: [/^\/api\//, /^\/\.well-known\//],
        // Deliberately no runtimeCaching: lesson content is user-scoped and
        // LLM-generated, and useOnlineStatus polls /health to distinguish
        // "offline" from "backend down" — a cached response there would make
        // the connection indicator lie.
        cleanupOutdatedCaches: true,
      },
    }),
  ],
})
