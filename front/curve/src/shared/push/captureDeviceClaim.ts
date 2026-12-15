/**
 * Side-effect module: main.tsx imports it FIRST.
 *
 * `createBrowserRouter` runs when router.tsx is evaluated, which is while
 * main.tsx's imports are still resolving — before any statement in main.tsx's
 * body. It snapshots `window.location` then. So the claim has to come off the
 * address during import evaluation, ahead of App and the router, or the
 * router's own copy of the URL keeps it and can write it back on a later
 * navigation that preserves the query.
 *
 * Its only imports (deviceLink → api/client, utils/storage) import nothing,
 * so nothing that reads the URL can be evaluated before this runs.
 */
import { resolveDeviceClaim } from './deviceLink'
import { resolveNotificationPrompt } from './notificationPrompt'

resolveDeviceClaim()
resolveNotificationPrompt()
