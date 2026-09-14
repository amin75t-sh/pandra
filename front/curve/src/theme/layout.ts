export const APP_MAX_WIDTH = 480
export const APP_INLINE_GUTTER = 'clamp(12px, 4.25vw, 20px)'
export const FIXED_APP_SURFACE_WIDTH = `min(100%, ${APP_MAX_WIDTH}px)`
export const BOTTOM_NAV_HEIGHT = 64
export const BOTTOM_SAFE_AREA = 'env(safe-area-inset-bottom, 0px)'
/**
 * Space the bottom nav takes at the bottom of the screen — the nav's height
 * plus the safe area, or just the safe area when the nav is hidden (`noNav`
 * route or `?b=none`). Set by AppLayout; use it for anything fixed above the
 * nav or padded to clear it, so it follows the nav instead of a constant.
 */
export const BOTTOM_NAV_OFFSET = 'var(--ta-bottom-nav-offset)'
