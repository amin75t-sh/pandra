# Mobile responsive design

## Context

The PWA was implemented against a 360px Figma canvas. The authenticated shell
and bottom navigation are currently capped at 360px, while many page-level
dimensions assume that exact width. On narrower phones this can cause clipping
or cramped controls, and on wider phones it leaves usable space unused.

## Goal

Make every user-facing route fluid and usable from 320px through 480px without
changing the product's established visual identity. On larger viewports the PWA
remains a centered app column rather than expanding into a desktop dashboard.

## Supported viewport model

- 320px to 479px: full-width mobile layout with compact, fluid gutters.
- 480px and above: centered app column capped at 480px.
- The layout must tolerate safe-area insets and dynamic mobile viewport height.
- Verification widths are 320px, 360px, 390px, 430px, and 480px.

## Architecture

### Responsive layout primitives

Add shared layout dimensions to the theme layer instead of repeating page-local
viewport calculations. The shared model will define:

- a 480px app-column maximum;
- fluid inline gutters that shrink on narrow phones and grow on wider phones;
- bottom navigation height and safe-area clearance;
- reusable CSS expressions for fixed full-width overlays and composers.

`AppLayout` and `AuthLayout` will consume these dimensions. Page components may
override spacing only where their content genuinely requires it.

### Application shell

The authenticated shell will use the full available phone width and cap itself
at 480px on larger viewports. Its main content padding will be responsive rather
than fixed at 16px. Borders used to distinguish the centered column will only be
visible when the viewport is wider than the column.

The authentication shell will follow the same width contract so onboarding and
authenticated routes do not jump between different mobile geometries.

### Fixed and sticky UI

Bottom navigation, quiz actions, tutor composer, lesson actions, sheets, and
other viewport-fixed elements must align with the same app column. Their width
will be calculated from the viewport and the shared maximum, with safe-area
padding where applicable. Content padding-bottom will clear the real height of
these elements at every supported width.

### Page-level audit

Every route registered in `src/app/router.tsx` will be audited for:

- fixed widths or minimum widths that can overflow at 320px;
- rigid heights that clip wrapped Persian text;
- images and illustrations that do not scale with their container;
- multi-column grids that need a compact breakpoint;
- controls smaller than the 48px touch-target standard;
- long text, mathematical content, chips, tabs, and cards that cannot wrap;
- absolute or fixed positioning based on the old 360px canvas;
- horizontal scroll not explicitly required by the interaction.

Fixed dimensions that describe icons, touch targets, or intentional artwork are
allowed. Layout dimensions must be fluid or breakpoint-aware.

## Visual behavior

The existing palette, typography, RTL direction, radii, and overall composition
stay intact. This is a responsive correction, not a visual redesign. The main
visual change is that spacing and scale respond smoothly to the device width:

- 320px uses compact gutters and allows text/actions to wrap where necessary;
- 360px remains visually close to the Figma reference;
- 390px to 480px uses the additional space without stretching text excessively;
- larger screens show a centered 480px app surface.

## Accessibility and platform behavior

- No essential content or action may require horizontal viewport scrolling.
- Keyboard focus indicators must remain visible and unobscured by fixed bars.
- Bottom-fixed UI must account for `env(safe-area-inset-bottom)`.
- Dynamic viewport units (`dvh`/`svh`) remain the source for full-height screens.
- Existing reduced-motion and RTL behavior must be preserved.

## Testing

### Automated checks

Add a static responsive audit that fails when shared shells regress to the 360px
cap or when known full-width fixed surfaces stop using the shared width model.
Existing RTL/API tests, TypeScript build, and lint must continue to pass.

### Visual QA

Render representative routes at 320px, 360px, 390px, 430px, and 480px. Check:

- no horizontal overflow;
- fixed navigation and actions align with the page column;
- headers, cards, forms, grids, sheets, and Persian text remain readable;
- interactive controls stay reachable above fixed UI;
- both light and dark schemes retain correct surfaces and borders.

Authenticated routes that cannot be populated from local data will still be
checked at the shell/component level and through available preview or fixture
states.

## Non-goals

- A tablet or desktop-specific dashboard layout.
- New visual branding, typography, colors, or navigation structure.
- Backend/API changes.
- Rebuilding intentional horizontal carousels as vertical lists.

## Completion criteria

The work is complete when all registered routes conform to the shared responsive
width model, no unintended horizontal overflow appears at the verification
widths, fixed UI aligns correctly, and the automated build, lint, RTL, API, and
responsive checks pass.
