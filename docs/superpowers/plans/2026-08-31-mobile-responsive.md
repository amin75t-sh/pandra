# Mobile Responsive Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every PWA route fluid and usable from 320px through 480px while keeping a centered 480px app column on larger viewports.

**Architecture:** A new `theme/layout.ts` module owns the shared app-column, gutter, safe-area, and fixed-surface CSS values. Application shells and viewport-fixed components consume those values, while page-level responsive corrections remain next to the affected content. A source audit guards the shared contract and browser-width QA verifies real layout behavior.

**Tech Stack:** React 19, TypeScript 6, MUI 9 `sx`, Vite 8, Node.js audit scripts, RTL CSS logical properties

**Spec:** `docs/superpowers/specs/2026-08-31-mobile-responsive-design.md`

## Global Constraints

- The supported mobile viewport range is exactly 320px through 480px.
- Viewports wider than 480px retain a centered app column capped at 480px.
- Preserve the current palette, typography, RTL direction, radii, navigation structure, and visual identity.
- No essential content or action may require horizontal viewport scrolling.
- Bottom-fixed UI must account for `env(safe-area-inset-bottom)`.
- Keep intentional horizontal carousels and tab strips horizontally scrollable.
- Use dynamic mobile viewport units for full-height screens.
- Do not change backend APIs or add a tablet/desktop dashboard layout.

## File map

- `front/curve/src/theme/layout.ts`: single source of responsive layout dimensions and CSS expressions.
- `front/curve/src/layouts/AppLayout.tsx`: authenticated fluid shell.
- `front/curve/src/layouts/AuthLayout.tsx`: onboarding fluid shell.
- `front/curve/src/shared/components/BottomNav.tsx`: fixed navigation aligned to the shared shell.
- `front/curve/src/index.css`: root overflow guard and mobile text-size behavior.
- `front/curve/scripts/responsive-audit.mjs`: regression audit for the shared width contract and unsafe viewport-fixed widths.
- `front/curve/package.json`: exposes the responsive audit command.
- Page and component files listed per task: content-specific narrow-width corrections only.

---

### Task 1: Shared responsive contract and application shells

**Files:**
- Create: `front/curve/scripts/responsive-audit.mjs`
- Create: `front/curve/src/theme/layout.ts`
- Modify: `front/curve/package.json`
- Modify: `front/curve/src/layouts/AppLayout.tsx`
- Modify: `front/curve/src/layouts/AuthLayout.tsx`
- Modify: `front/curve/src/shared/components/BottomNav.tsx`
- Modify: `front/curve/src/index.css`

**Interfaces:**
- Produces: `APP_MAX_WIDTH`, `APP_INLINE_GUTTER`, `FIXED_APP_SURFACE_WIDTH`, `BOTTOM_NAV_HEIGHT`, and `BOTTOM_SAFE_AREA` string/number exports from `theme/layout.ts`.
- Consumes: existing MUI `sx`, theme tokens, and logical CSS properties.

- [ ] **Step 1: Write the failing shared-contract audit**

Create `scripts/responsive-audit.mjs` with source assertions that read the two layouts, bottom navigation, and `theme/layout.ts`. Require the five named exports, require both layouts and BottomNav to import `theme/layout`, reject `maxWidth: 360`, and require `overflow-x: clip` in `index.css`. Use this exact failure shape:

```js
import { readFile } from 'node:fs/promises'
import process from 'node:process'

const files = {
  appLayout: 'src/layouts/AppLayout.tsx',
  authLayout: 'src/layouts/AuthLayout.tsx',
  bottomNav: 'src/shared/components/BottomNav.tsx',
  layout: 'src/theme/layout.ts',
  css: 'src/index.css',
}

const source = Object.fromEntries(
  await Promise.all(Object.entries(files).map(async ([key, path]) => [key, await readFile(path, 'utf8').catch(() => '')])),
)
const failures = []
const requireMatch = (key, pattern, message) => {
  if (!pattern.test(source[key])) failures.push(`${files[key]}: ${message}`)
}

for (const name of ['APP_MAX_WIDTH', 'APP_INLINE_GUTTER', 'FIXED_APP_SURFACE_WIDTH', 'BOTTOM_NAV_HEIGHT', 'BOTTOM_SAFE_AREA']) {
  requireMatch('layout', new RegExp(`export const ${name}\\b`), `missing ${name}`)
}
for (const key of ['appLayout', 'authLayout', 'bottomNav']) {
  requireMatch(key, /from ['"]\.\.\/theme\/layout['"]|from ['"]\.\.\/\.\.\/theme\/layout['"]/, 'must consume shared layout values')
  if (/maxWidth:\s*360\b/.test(source[key])) failures.push(`${files[key]}: fixed 360px shell is forbidden`)
}
requireMatch('css', /overflow-x:\s*clip/, 'root viewport must clip accidental paint overflow')

if (failures.length) {
  console.error(failures.join('\n'))
  process.exitCode = 1
} else {
  console.log('Responsive audit passed')
}
```

- [ ] **Step 2: Run the audit and verify it fails**

Run: `cd front/curve && node scripts/responsive-audit.mjs`

Expected: FAIL for the missing `theme/layout.ts` exports, missing imports, old `maxWidth: 360`, and missing root overflow rule.

- [ ] **Step 3: Implement shared responsive values**

Create `src/theme/layout.ts` with this public contract:

```ts
export const APP_MAX_WIDTH = 480
export const APP_INLINE_GUTTER = 'clamp(12px, 4.25vw, 20px)'
export const FIXED_APP_SURFACE_WIDTH = `min(100%, ${APP_MAX_WIDTH}px)`
export const BOTTOM_NAV_HEIGHT = 64
export const BOTTOM_SAFE_AREA = 'env(safe-area-inset-bottom, 0px)'
```

Update both shells to use `APP_MAX_WIDTH`; update AppLayout main padding to `APP_INLINE_GUTTER`; make the column border conditional with an `@media (min-width: 481px)` rule. Update BottomNav to use `FIXED_APP_SURFACE_WIDTH`, `BOTTOM_NAV_HEIGHT`, and safe-area-aware height/padding. Add `box-sizing: border-box`, `min-width: 0`, and root `overflow-x: clip` guards in `index.css` without hiding intentional component-level scrolling.

- [ ] **Step 4: Register and run the audit**

Add `"test:responsive": "node scripts/responsive-audit.mjs"` to `package.json`.

Run: `cd front/curve && pnpm test:responsive && pnpm test:rtl && pnpm build`

Expected: all commands PASS.

- [ ] **Step 5: Commit the shared contract**

```bash
git add front/curve/scripts/responsive-audit.mjs front/curve/src/theme/layout.ts front/curve/package.json front/curve/src/layouts/AppLayout.tsx front/curve/src/layouts/AuthLayout.tsx front/curve/src/shared/components/BottomNav.tsx front/curve/src/index.css
git commit -m "fix: make app shells fluid on mobile"
```

---

### Task 2: Viewport-fixed actions, composers, sheets, and toasts

**Files:**
- Modify: `front/curve/scripts/responsive-audit.mjs`
- Modify: `front/curve/src/pages/AdaptiveLearning/components/LessonStageCard.tsx`
- Modify: `front/curve/src/pages/Focus/components/FocusTimerSheets.tsx`
- Modify: `front/curve/src/pages/Quiz/QuizPage.tsx`
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`
- Modify: `front/curve/src/shared/components/Toast.tsx`

**Interfaces:**
- Consumes: `FIXED_APP_SURFACE_WIDTH`, `APP_INLINE_GUTTER`, and `BOTTOM_SAFE_AREA` from Task 1.
- Produces: all fixed surfaces aligned to the same 480px-centered shell and safe-area bottom inset.

- [ ] **Step 1: Extend the audit for fixed surfaces**

Add a `fixedSurfaceFiles` array containing the five production files above. For each source containing `position: 'fixed'`, assert an import from `theme/layout` and usage of `FIXED_APP_SURFACE_WIDTH`; for bottom-fixed files assert usage of `BOTTOM_SAFE_AREA`. Keep Toast exempt from the width assertion only if it remains inline-centered with both `maxWidth` and responsive inline insets.

- [ ] **Step 2: Run the audit and verify it fails**

Run: `cd front/curve && pnpm test:responsive`

Expected: FAIL listing the fixed surfaces that still use local 360/394px expressions or fixed bottom spacing.

- [ ] **Step 3: Align all fixed surfaces**

Import the shared values into each file. Replace local expressions such as `min(100% - 36px, 394px)` and fixed 360px sheet widths with shell-relative widths. Use `calc(${APP_INLINE_GUTTER} + env(safe-area-inset-bottom, 0px))` only where content padding and safe-area padding must be combined. Ensure overlay internals use `minWidth: 0`, text can wrap, and sheet heights use `maxHeight: 'min(90dvh, 560px)'` with overflow inside the sheet body.

- [ ] **Step 4: Run focused checks**

Run: `cd front/curve && pnpm test:responsive && pnpm test:rtl && pnpm build`

Expected: all commands PASS without new TypeScript or RTL violations.

- [ ] **Step 5: Commit fixed-surface work**

```bash
git add front/curve/scripts/responsive-audit.mjs front/curve/src/pages/AdaptiveLearning/components/LessonStageCard.tsx front/curve/src/pages/Focus/components/FocusTimerSheets.tsx front/curve/src/pages/Quiz/QuizPage.tsx front/curve/src/pages/Tutor/TutorPage.tsx front/curve/src/shared/components/Toast.tsx
git commit -m "fix: align fixed mobile surfaces"
```

---

### Task 3: Authentication and first-run routes

**Files:**
- Modify: `front/curve/scripts/responsive-audit.mjs`
- Modify: `front/curve/src/pages/Splash/SplashPage.tsx`
- Modify: `front/curve/src/pages/Phone/PhonePage.tsx`
- Modify: `front/curve/src/pages/Otp/OtpPage.tsx`
- Modify: `front/curve/src/pages/Welcome/WelcomePage.tsx`
- Modify: `front/curve/src/pages/CompleteProfile/CompleteProfilePage.tsx`

**Interfaces:**
- Consumes: fluid AuthLayout from Task 1 and the global 320px minimum viewport contract.
- Produces: onboarding pages with fluid artwork, wrapping Persian copy, and reachable CTAs at short viewport heights.

- [ ] **Step 1: Add narrow-page audit rules**

Extend `responsive-audit.mjs` to scan the five page files and fail on layout-level `width` or `minWidth` numeric values greater than 288 unless the same style object includes `maxWidth: '100%'`. Fail on fixed content heights greater than 240 unless paired with viewport-relative `maxHeight` or scroll behavior. Report file and matched source fragment.

- [ ] **Step 2: Run the audit and verify it reports existing rigid dimensions**

Run: `cd front/curve && pnpm test:responsive`

Expected: FAIL for each existing onboarding dimension that cannot fit the 320px viewport after gutters.

- [ ] **Step 3: Correct onboarding layout behavior**

Replace rigid artwork/content widths with `width: 'min(100%, …px)'`, use `clamp()` only for page-level illustration size and vertical spacing, add `minWidth: 0` to text/form grid children, and allow CTA groups to wrap or stack below 360px. Preserve 48px minimum touch targets and use `minHeight: 100dvh` rather than fixed screen heights.

- [ ] **Step 4: Run checks**

Run: `cd front/curve && pnpm test:responsive && pnpm lint && pnpm build`

Expected: all commands PASS.

- [ ] **Step 5: Commit onboarding corrections**

```bash
git add front/curve/scripts/responsive-audit.mjs front/curve/src/pages/Splash/SplashPage.tsx front/curve/src/pages/Phone/PhonePage.tsx front/curve/src/pages/Otp/OtpPage.tsx front/curve/src/pages/Welcome/WelcomePage.tsx front/curve/src/pages/CompleteProfile/CompleteProfilePage.tsx
git commit -m "fix: adapt onboarding pages to narrow phones"
```

---

### Task 4: Home, roadmap, lesson, and adaptive-learning routes

**Files:**
- Modify: `front/curve/scripts/responsive-audit.mjs`
- Modify: `front/curve/src/pages/Home/components/HomeHeader.tsx`
- Modify: `front/curve/src/pages/Home/components/QuickTileGrid.tsx`
- Modify: `front/curve/src/pages/Home/components/PlanList.tsx`
- Modify: `front/curve/src/pages/Home/components/RoadmapTeaser.tsx`
- Modify: `front/curve/src/pages/Roadmap/RoadmapPage.tsx`
- Modify: `front/curve/src/pages/Roadmap/components/RoadmapCard.tsx`
- Modify: `front/curve/src/pages/RoadmapDetail/RoadmapDetailPage.tsx`
- Modify: `front/curve/src/pages/RoadmapDetail/components/RoadStep.tsx`
- Modify: `front/curve/src/pages/Lesson/LessonPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/CreateTopicSessionPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/DiagnosticPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/RoadmapReviewPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/LearningSessionPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/AdaptationReviewPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/components/ScopeSelector.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/components/LearningBookmark.tsx`

**Interfaces:**
- Consumes: shared shell gutters and fixed lesson action behavior from Tasks 1 and 2.
- Produces: content cards/grids that shrink to 288px content width, wrap metadata, and preserve intentional horizontal step/tab scrollers.

- [ ] **Step 1: Add content-grid regression assertions**

Add assertions for known narrow risks: HomeHeader cannot retain `96px minmax(0, 1fr) 96px`; QuickTileGrid must contain an `@media (max-width: 339px)` compact rule; three-column card rows using `auto` must put `minWidth: 0` on their text column; learning bookmarks must not use unbounded `whiteSpace: 'nowrap'` for labels.

- [ ] **Step 2: Run the responsive audit and confirm those assertions fail**

Run: `cd front/curve && pnpm test:responsive`

Expected: FAIL for the header, quick-tile grid, card text columns, and bookmark label.

- [ ] **Step 3: Implement narrow-width content corrections**

Use responsive MUI values or targeted `@media (max-width: 339px)` styles. Collapse decorative symmetric header columns while keeping the centered title, allow two-column tile/profile grids to become one column only when their real minimum content width would be violated, replace layout heights with `minHeight`, add `minWidth: 0` and `overflowWrap: 'anywhere'` to long text/math containers, and let badges/metadata wrap. Do not remove intentional `overflowX: 'auto'` from carousel, filter-tab, or learning-step scrollers.

- [ ] **Step 4: Run all frontend checks**

Run: `cd front/curve && pnpm test:responsive && pnpm test:rtl && pnpm test:api && pnpm lint && pnpm build`

Expected: all commands PASS.

- [ ] **Step 5: Commit learning-route corrections**

```bash
git add front/curve/scripts/responsive-audit.mjs front/curve/src/pages/Home front/curve/src/pages/Roadmap front/curve/src/pages/RoadmapDetail front/curve/src/pages/Lesson front/curve/src/pages/AdaptiveLearning
git commit -m "fix: make learning routes responsive"
```

---

### Task 5: Focus, tutor, quiz, result, and competition routes

**Files:**
- Modify: `front/curve/scripts/responsive-audit.mjs`
- Modify: `front/curve/src/pages/Focus/FocusPage.tsx`
- Modify: `front/curve/src/pages/Focus/components/FocusTimerSheets.tsx`
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`
- Modify: `front/curve/src/pages/Tutor/components/SubjectTabs.tsx`
- Modify: `front/curve/src/pages/Tutor/components/TutorSourcesSheet.tsx`
- Modify: `front/curve/src/pages/Quiz/QuizPage.tsx`
- Modify: `front/curve/src/pages/Result/ResultPage.tsx`
- Modify: `front/curve/src/pages/Competition/CompetitionPage.tsx`

**Interfaces:**
- Consumes: fixed-surface contract from Task 2.
- Produces: timer controls, chat composer/messages, quiz choices, result summaries, and competition artwork that fit the supported viewport range.

- [ ] **Step 1: Add interaction-layout assertions**

Require Focus controls to include a single-column rule below 340px, Tutor composer grids to use `minmax(0, 1fr)`, Quiz answer rows to use a shrinkable center column, and all page illustrations to use `maxWidth: '100%'` or a `min(…, …px)` expression.

- [ ] **Step 2: Run the audit and verify current interaction layouts fail**

Run: `cd front/curve && pnpm test:responsive`

Expected: FAIL for any two-button control, composer, answer row, or illustration that cannot shrink safely.

- [ ] **Step 3: Correct interaction layouts**

Stack Focus actions below 340px; preserve 48px tap targets; change Tutor and Quiz center tracks to `minmax(0, 1fr)`; apply `overflowWrap: 'anywhere'` to message, source, and answer content; make images fluid; replace rigid card heights with `minHeight` when Persian copy can wrap. Keep subject/suggestion strips horizontally scrollable and keyboard reachable.

- [ ] **Step 4: Run all frontend checks**

Run: `cd front/curve && pnpm test:responsive && pnpm test:rtl && pnpm lint && pnpm build`

Expected: all commands PASS.

- [ ] **Step 5: Commit interaction-route corrections**

```bash
git add front/curve/scripts/responsive-audit.mjs front/curve/src/pages/Focus front/curve/src/pages/Tutor front/curve/src/pages/Quiz front/curve/src/pages/Result front/curve/src/pages/Competition
git commit -m "fix: adapt interactive routes to mobile widths"
```

---

### Task 6: Profile, progress, settings, support, and notifications routes

**Files:**
- Modify: `front/curve/scripts/responsive-audit.mjs`
- Modify: `front/curve/src/pages/Profile/ProfilePage.tsx`
- Modify: `front/curve/src/pages/Profile/PersonalizationPage.tsx`
- Modify: `front/curve/src/pages/Profile/SettingsPage.tsx`
- Modify: `front/curve/src/pages/Profile/AchievementsPage.tsx`
- Modify: `front/curve/src/pages/Profile/SupportPage.tsx`
- Modify: `front/curve/src/pages/Profile/LegalPage.tsx`
- Modify: `front/curve/src/pages/Profile/AboutPage.tsx`
- Modify: `front/curve/src/pages/Profile/components/SettingsList.tsx`
- Modify: `front/curve/src/pages/Profile/components/ThemeSettingButton.tsx`
- Modify: `front/curve/src/pages/Progress/ProgressPage.tsx`
- Modify: `front/curve/src/pages/Notifications/NotificationsPage.tsx`

**Interfaces:**
- Consumes: shared authenticated shell width from Task 1.
- Produces: responsive identity headers, avatar grids, settings rows, achievement grids, statistics, legal copy, and notification rows.

- [ ] **Step 1: Add account-layout assertions**

Require Personalization header to replace `92px minmax(0, 1fr) 92px` with shrinkable edge tracks, avatar grids to expose a compact column count below 340px, two-column achievement/stat grids to define a narrow fallback, and notification grids to use `minmax(0, 1fr)` for text.

- [ ] **Step 2: Run the responsive audit and verify it fails**

Run: `cd front/curve && pnpm test:responsive`

Expected: FAIL for the rigid personalization header, grid fallbacks, and notification text track.

- [ ] **Step 3: Correct account and notification layouts**

Use shrinkable header edge tracks; reduce avatar columns only at the compact breakpoint; switch card grids to one column only when content requires it; keep labels wrapping; add `minWidth: 0` and logical overflow handling to settings and notifications; ensure long legal/support copy uses `overflowWrap: 'anywhere'`. Preserve intentional LTR direction only for numeric charts and avatar ordering.

- [ ] **Step 4: Run all frontend checks**

Run: `cd front/curve && pnpm test:responsive && pnpm test:rtl && pnpm test:api && pnpm lint && pnpm build`

Expected: all commands PASS.

- [ ] **Step 5: Commit account-route corrections**

```bash
git add front/curve/scripts/responsive-audit.mjs front/curve/src/pages/Profile front/curve/src/pages/Progress front/curve/src/pages/Notifications
git commit -m "fix: make account routes responsive"
```

---

### Task 7: Cross-route browser QA and final regression pass

**Files:**
- Modify if failures are found: only files already listed in Tasks 1–6
- Update: `front/curve/scripts/responsive-audit.mjs` only for a concrete regression discovered during QA

**Interfaces:**
- Consumes: completed responsive implementation from Tasks 1–6.
- Produces: evidence that representative routes fit at 320px, 360px, 390px, 430px, and 480px in light and dark schemes.

- [ ] **Step 1: Start the production-like frontend**

Run: `cd front/curve && pnpm build && pnpm preview --host 127.0.0.1`

Expected: Vite preview starts successfully and serves the built app.

- [ ] **Step 2: Inspect representative route groups at every verification width**

Check one route from each group: onboarding (`/phone`), home (`/app/home`), roadmap/lesson, adaptive learning, tutor, focus, quiz/result, profile/personalization, and notifications. At each width, evaluate `document.documentElement.scrollWidth <= window.innerWidth`, inspect fixed surface alignment, scroll to the last action, and verify both color schemes.

- [ ] **Step 3: Write a failing audit assertion for every reproducible regression**

For each discovered issue, add a source-contract assertion to `responsive-audit.mjs` that names the affected file and required responsive behavior. Run `pnpm test:responsive` and confirm the new assertion fails before changing production code.

- [ ] **Step 4: Apply the minimal correction and rerun the affected width**

Change only the component responsible for the regression, run `pnpm test:responsive`, and repeat the exact route/width inspection until the overflow or overlap is gone.

- [ ] **Step 5: Run the complete verification suite**

Run: `cd front/curve && pnpm test:responsive && pnpm test:rtl && pnpm test:api && pnpm lint && pnpm build`

Expected: every command exits 0 with no responsive-audit, RTL, API mapping, lint, TypeScript, or Vite build failure.

- [ ] **Step 6: Review the final diff and commit QA fixes**

Run: `git diff --check && git status --short && git diff --stat`

Expected: no whitespace errors and only responsive-scope files changed.

```bash
git add front/curve
git commit -m "test: verify responsive mobile layouts"
```
