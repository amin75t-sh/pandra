// First, before anything that builds the router: see the module's comment.
import './shared/push/captureDeviceClaim'
import { startVisit } from './shared/entry/visit'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Vazirmatn only: the Figma type variables resolve to it for every role, so the
// Estedad heading face was dropped along with its three woff2 subsets.
import '@fontsource-variable/vazirmatn'
import './index.css'
import './theme/animations.css'
import App from './App'
import { resolveBottomNavHidden } from './shared/hooks/useBottomNavHidden'
import { resolveInAppHost } from './shared/hooks/useInAppHost'
import { captureReferral } from './shared/referral/referral'
import { initServiceWorker } from './shared/pwa/serviceWorker'

// Capture `?b=none` and `?src=twa` before any redirect (splash, login) can
// drop the query.
resolveBottomNavHidden(window.location.search)
startVisit(resolveInAppHost(window.location.search), __APP_VERSION__)
captureReferral(window.location.search)

// Prompt-mode worker: a new build waits for the update sheet (AppUpdateSheet).
initServiceWorker()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
