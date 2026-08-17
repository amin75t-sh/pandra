# React + TypeScript + Vite

## PWA

`vite-plugin-pwa` (generateSW) makes the app installable and boots the shell
offline. It only runs on `pnpm build` — `pnpm dev` serves no service worker.

- **Updates are automatic** (`registerType: 'autoUpdate'`). A new deploy takes
  effect on the next navigation; there is no "reload?" prompt to wire up.
- **Only the shell is precached** — JS/CSS/HTML plus the woff2 fonts and webp
  mascots, which Workbox's default patterns would otherwise skip. Nothing under
  `/api/` is cached, so lesson content and `useOnlineStatus`'s probe always hit
  the network.
- **Icons are committed build artifacts** in `public/`. Regenerate them with
  `pnpm make-app-icon` after changing the mascot or the brand color; see the
  header of `scripts/make-app-icon.mjs` for how the sizes are derived.

Serving requires two things `nginx.conf` already does: `no-store` on `sw.js`
(a cached worker pins clients to an old deploy) and an explicit
`application/manifest+json` type for `manifest.webmanifest` (absent from
nginx's default `mime.types`, and Chrome ignores a manifest without it).

This template provides a minimal setup to get React working in Vite with HMR and some Oxlint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the Oxlint configuration

If you are developing a production application, we recommend enabling type-aware lint rules by installing `oxlint-tsgolint` and editing `.oxlintrc.json`:

```json
{
  "$schema": "./node_modules/oxlint/configuration_schema.json",
  "plugins": ["react", "typescript", "oxc"],
  "options": {
    "typeAware": true
  },
  "rules": {
    "react/rules-of-hooks": "error",
    "react/only-export-components": ["warn", { "allowConstantExport": true }]
  }
}
```

See the [Oxlint rules documentation](https://oxc.rs/docs/guide/usage/linter/rules) for the full list of rules and categories.
