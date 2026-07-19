# Frontend RTL System Design

## Goal

Make every screen in `front/curve` follow standard Persian right-to-left layout semantics while preserving narrowly scoped left-to-right presentation for phone numbers, OTP codes, equations, timers, XP values, and English identifiers.

## Root Cause

The document, MUI theme, and Emotion cache are already configured for RTL. The defects come from declaring physical direction and alignment values inside MUI `sx` objects that are subsequently transformed by `stylis-plugin-rtl`. Verified examples include `direction: 'rtl'` rendering as computed LTR in `BottomNav`, and `textAlign: 'right'` rendering as computed left alignment.

The code also mixes logical RTL flow with physical `left` and `right` positioning and assumes inconsistent child order in flex and grid containers. This makes individual screens look mirrored differently even though the application claims to be RTL.

## Direction Contract

- `index.html` remains the single global source of truth with `lang="fa"` and `dir="rtl"`.
- The MUI theme remains `direction: 'rtl'`, and the RTL Emotion cache remains enabled.
- Components inherit RTL. They do not redeclare `direction: 'rtl'` inside `sx`.
- Persian text uses `textAlign: 'start'` or inherited alignment; trailing controls use `end` when an explicit alignment is needed.
- Physical positioning is replaced with logical properties such as `insetInlineStart`, `insetInlineEnd`, `marginInlineStart`, `marginInlineEnd`, `paddingInlineStart`, and `paddingInlineEnd` whenever the position has directional meaning.
- Direction-neutral centering may continue to use transforms only when the element remains centered in both directions.

## LTR Islands

Intentional LTR content uses a DOM `dir="ltr"` attribute rather than an `sx.direction` declaration. This applies only to:

- phone-number input and country prefix;
- OTP digit groups;
- equations and Latin answer labels;
- timers, clocks, XP counters, and other fixed-format numeric strings;
- English-only identifiers such as `AI Teacher` when bidi isolation is required.

An LTR island must not change the direction of its surrounding flex or grid layout unless that entire local layout is semantically LTR.

## Shared Component Rules

- `BottomNav`: the first semantic tab, Home, appears at the far right; Profile appears at the far left. The nav inherits RTL instead of redeclaring it.
- `AppHeader`: title/leading content is at inline-start (right), and an optional action is at inline-end (left).
- `BackHeader`: the back control is at inline-start (right), points right, and the title follows it without using `row-reverse` as a patch.
- `StatusBar`: clock and device indicators use intentional, documented LTR/RTL islands so their visual order is stable.
- Buttons, chips, list rows, cards, and icon/text pairs place the leading icon on the right and trailing status/action content on the left.
- Progress bars and timeline rails use logical positioning; their fill direction is explicitly chosen rather than inherited accidentally.

## Page Audit Scope

Every routed screen and its page-specific components are included:

- Splash, Phone, OTP, Welcome;
- Home;
- Roadmap and Roadmap Detail;
- Tutor;
- Focus;
- Profile;
- Quiz and Result;
- Notifications;
- shared App/Auth layouts and fixed BottomNav.

For each screen, flex and grid child order, text alignment, leading/trailing icons, back navigation, badges, fixed composers/footers, timelines, and absolute decorations are checked against the direction contract.

## Regression Protection

A lightweight source audit is added using the existing Node runtime. It fails on new direction-sensitive physical declarations in application TSX/CSS, including:

- `direction: 'rtl'` or `direction: 'ltr'` inside `sx`;
- `textAlign: 'right'` or `textAlign: 'left'` for ordinary UI text;
- directional `left` or `right` positioning where a logical property is required;
- `row-reverse` used solely to compensate for RTL mistakes.

The audit supports a small, explicit allowlist for direction-neutral centering and decorative geometry. Intentional LTR content must use `dir="ltr"` so it remains visible to code review and the audit.

## Verification

- Run the RTL audit before implementation and confirm it fails on the existing defects.
- Fix shared infrastructure and components, then page-level exceptions.
- Run the audit again and confirm it passes.
- Run `pnpm lint` and `pnpm build`.
- Render every route at an approximately 390-pixel mobile viewport and inspect computed direction plus screenshots.
- Verify Home is the rightmost bottom-navigation item, back controls are on the right, Persian text starts on the right, and intentional LTR islands retain their internal ordering.
- Verify no horizontal overflow or fixed-element displacement at mobile and desktop widths.

## Non-Goals

- No visual redesign, color change, typography change, API integration, or mock-data replacement.
- No modification of backend code.
- No unrelated cleanup of the current dirty worktree.
