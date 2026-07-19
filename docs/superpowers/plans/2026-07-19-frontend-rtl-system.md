# Frontend RTL System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every routed screen in `front/curve` obey standard Persian RTL layout while preserving explicit DOM-level LTR islands for fixed-format Latin and numeric content.

**Architecture:** Keep the existing document, MUI theme, and Emotion RTL cache as the single global direction system. Remove component-level physical direction overrides, express leading/trailing layout with logical CSS properties and natural RTL DOM flow, and protect the contract with a dependency-free Node source audit plus browser verification of every route.

**Tech Stack:** React 19, TypeScript 6, MUI 9, Emotion, `stylis-plugin-rtl`, Vite 8, Node.js, pnpm, oxlint.

## Global Constraints

- Keep `index.html` as the global source of truth with `lang="fa"` and `dir="rtl"`.
- Keep the MUI theme `direction: 'rtl'` and the RTL Emotion cache enabled.
- Do not redeclare RTL direction inside component `sx` objects.
- Use `start`/`end` and logical inset, margin, and padding properties for directional layout.
- Use DOM `dir="ltr"` only for phone numbers, OTP digits, equations, Latin answer labels, timers, clocks, XP counters, and English identifiers that require bidi isolation.
- Home must be the rightmost bottom-navigation item; Profile must be the leftmost.
- Back controls must be on the right, point right, and precede the title in natural RTL flow.
- Do not redesign visuals, change colors or typography, integrate APIs, replace mock data, modify backend code, or clean unrelated dirty-worktree changes.
- Preserve all pre-existing user changes and commit only files belonging to the current task.

---

## File Map

- `front/curve/scripts/rtl-audit.mjs`: dependency-free policy check for forbidden direction-sensitive physical declarations.
- `front/curve/package.json`: exposes the audit as `pnpm test:rtl`.
- `front/curve/src/shared/components/{AppHeader,BottomNav,ProgressTrack,StatusBar,Toast}.tsx`: shared RTL behavior and fixed-position primitives.
- `front/curve/src/pages/{Phone,Otp}/components/*.tsx`: explicit DOM LTR islands for user-entered numeric data.
- `front/curve/src/pages/{Home,Roadmap,RoadmapDetail}/**/*.tsx`: leading text, cards, rails, markers, and timeline actions.
- `front/curve/src/pages/{Tutor,Focus,Profile}/**/*.tsx`: composer centering, chat flow, timer, XP, badges, and settings rows.
- `front/curve/src/pages/{Quiz,Result,Notifications}/**/*.tsx`: answer flow, fixed footer, equations, score/time islands, and lock-screen actions.
- `front/curve/src/pages/{Splash,Welcome}/*.tsx` and `front/curve/src/layouts/*.tsx`: route-level regression inspection; modify only if rendered verification exposes a direction defect.

---

### Task 1: Add a Failing RTL Policy Audit

**Files:**
- Create: `front/curve/scripts/rtl-audit.mjs`
- Modify: `front/curve/package.json`

**Interfaces:**
- Consumes: application source files under `front/curve/src`.
- Produces: `pnpm test:rtl`, exiting `0` with `RTL audit passed` or `1` with one `relative/path:line rule message` per violation.

- [ ] **Step 1: Create the audit with explicit rules and one global-theme exemption**

Create `front/curve/scripts/rtl-audit.mjs` with this complete implementation:

```js
import { readdir, readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { extname, join, relative } from 'node:path'
import process from 'node:process'

const sourceRoot = fileURLToPath(new URL('../src/', import.meta.url))
const extensions = new Set(['.ts', '.tsx', '.css'])
const allowlist = new Set([
  'theme/theme.ts:10:sx-direction',
])
const rules = [
  ['sx-direction', /\bdirection\s*:\s*['"](?:rtl|ltr)['"]/, 'use inherited RTL or a DOM dir attribute for an LTR island'],
  ['physical-text-align', /\btextAlign\s*:\s*['"](?:left|right)['"]/, 'use start, end, center, or inherited alignment'],
  ['rtl-row-reverse', /\bflexDirection\s*:\s*['"]row-reverse['"]/, 'use semantic DOM order with natural RTL flow'],
  ['physical-inset', /\b(?:left|right)\s*:/, 'use insetInlineStart or insetInlineEnd'],
]

async function collect(directory) {
  const entries = await readdir(directory, { withFileTypes: true })
  const nested = await Promise.all(entries.map((entry) => {
    const path = join(directory, entry.name)
    return entry.isDirectory() ? collect(path) : extensions.has(extname(path)) ? [path] : []
  }))
  return nested.flat()
}

const failures = []
for (const file of await collect(sourceRoot)) {
  const path = relative(sourceRoot, file)
  const lines = (await readFile(file, 'utf8')).split('\n')
  lines.forEach((line, index) => {
    for (const [rule, pattern, message] of rules) {
      const key = `${path}:${index + 1}:${rule}`
      if (pattern.test(line) && !allowlist.has(key)) failures.push(`${key} ${message}`)
    }
  })
}

if (failures.length > 0) {
  console.error(failures.join('\n'))
  process.exitCode = 1
} else {
  console.log('RTL audit passed')
}
```

- [ ] **Step 2: Expose the audit through pnpm**

Add this entry to the existing `scripts` object in `front/curve/package.json`:

```json
"test:rtl": "node scripts/rtl-audit.mjs"
```

- [ ] **Step 3: Run the audit and verify the red state**

Run from `front/curve`:

```bash
rtk pnpm test:rtl
```

Expected: exit code `1`; output names existing violations in `BottomNav.tsx`, `PhoneField.tsx`, `OtpInput.tsx`, `ProgressTrack.tsx`, `StatusBar.tsx`, and page files. If it exits `0`, strengthen the regex before continuing.

- [ ] **Step 4: Commit the regression guard**

```bash
rtk git add front/curve/scripts/rtl-audit.mjs front/curve/package.json
rtk git commit -m "test(front): add RTL policy audit"
```

Expected: only the new audit and package script are committed.

---

### Task 2: Fix Shared Direction and Numeric-Input Primitives

**Files:**
- Modify: `front/curve/src/shared/components/AppHeader.tsx`
- Modify: `front/curve/src/shared/components/BottomNav.tsx`
- Modify: `front/curve/src/shared/components/ProgressTrack.tsx`
- Modify: `front/curve/src/shared/components/StatusBar.tsx`
- Modify: `front/curve/src/shared/components/Toast.tsx`
- Modify: `front/curve/src/pages/Phone/components/PhoneField.tsx`
- Modify: `front/curve/src/pages/Otp/components/OtpInput.tsx`
- Modify: `front/curve/src/pages/Otp/components/ResendTimer.tsx`

**Interfaces:**
- Consumes: inherited document/theme RTL and existing component props without signature changes.
- Produces: shared headers/nav/fixed overlays with logical layout and DOM `dir="ltr"` numeric islands.

- [ ] **Step 1: Replace shared physical direction overrides**

Apply these exact transformations:

```tsx
// BottomNav root: preserve centered fixed container without physical left/right.
insetInlineStart: '50%',
transform: 'translateX(50%)',
// Delete `right: 'auto'` and `direction: 'rtl'`.

// Toast root: center with the same logical RTL-safe pair.
insetInlineStart: '50%',
transform: 'translateX(50%)',

// AppHeader/BackHeader text containers when an explicit value is present.
textAlign: 'start',
```

Keep the bottom-nav items in semantic order `[Home, Roadmap, Tutor, Focus, Profile]`; inherited RTL places the first item at the far right. Keep the back icon as the existing right-pointing icon and place the button before the title in the DOM.

- [ ] **Step 2: Make progress direction intentional**

Delete `direction: 'ltr'` from `ProgressTrack`. Anchor the fill to inline-start so progress grows from the Persian reading start:

```tsx
position: 'absolute',
insetBlock: 0,
insetInlineStart: 0,
width: `${value}%`,
```

Retain existing colors, dimensions, radius, transition, and clamping behavior.

- [ ] **Step 3: Convert fixed-format content to DOM LTR islands**

Remove every `sx={{ direction: 'ltr' }}` in the files in this task and put `dir="ltr"` on the smallest rendered DOM owner:

```tsx
<Box dir="ltr">...</Box>
<Typography dir="ltr">...</Typography>
```

For the phone input, replace the inline physical style with:

```tsx
slotProps={{ htmlInput: { inputMode: 'tel', dir: 'ltr' } }}
```

Keep centered OTP boxes centered; do not use their LTR island to reverse surrounding page layout. Put `dir="ltr"` on the OTP group and the resend countdown value, not on their parent page.

- [ ] **Step 4: Verify this slice**

Run:

```bash
rtk pnpm test:rtl
rtk pnpm lint
```

Expected: the audit still fails only in page-level files scheduled for Tasks 3–5; lint exits `0`.

- [ ] **Step 5: Commit shared primitives**

```bash
rtk git add front/curve/src/shared/components/AppHeader.tsx front/curve/src/shared/components/BottomNav.tsx front/curve/src/shared/components/ProgressTrack.tsx front/curve/src/shared/components/StatusBar.tsx front/curve/src/shared/components/Toast.tsx front/curve/src/pages/Phone/components/PhoneField.tsx front/curve/src/pages/Otp/components/OtpInput.tsx front/curve/src/pages/Otp/components/ResendTimer.tsx
rtk git commit -m "fix(front): correct shared RTL primitives"
```

---

### Task 3: Fix Home, Roadmap, and Roadmap Detail Flow

**Files:**
- Modify: `front/curve/src/pages/Home/HomePage.tsx`
- Modify: `front/curve/src/pages/Home/components/QuickTileGrid.tsx`
- Modify: `front/curve/src/pages/Home/components/RoadmapTeaser.tsx`
- Modify: `front/curve/src/pages/Roadmap/RoadmapPage.tsx`
- Modify: `front/curve/src/pages/Roadmap/components/FilterTabs.tsx`
- Modify: `front/curve/src/pages/Roadmap/components/RoadmapCard.tsx`
- Modify: `front/curve/src/pages/RoadmapDetail/RoadmapDetailPage.tsx`
- Modify: `front/curve/src/pages/RoadmapDetail/components/RoadStep.tsx`

**Interfaces:**
- Consumes: the corrected shared header, progress, and bottom navigation behavior from Task 2.
- Produces: RTL cards and a logical inline-start timeline with no physical right/left declarations.

- [ ] **Step 1: Correct text and card alignment**

Replace ordinary UI declarations in this task's files as follows:

```tsx
textAlign: 'right'  // remove when inherited alignment is sufficient
textAlign: 'start'  // use only when the component needs an explicit value
```

Keep centered titles and numerical graphics at `center`. Preserve each flex row's semantic DOM order: leading title/icon first, trailing badge/action last. Do not add `row-reverse`.

- [ ] **Step 2: Convert the roadmap rail and markers to logical positioning**

In `RoadmapDetailPage.tsx`, replace the rail's `right: '13px'` with:

```tsx
insetInlineStart: '13px',
```

In `RoadStep.tsx`, replace the marker offset and trailing action offset with logical equivalents:

```tsx
insetInlineStart: '-34px',
insetInlineEnd: '14px',
```

Use logical inline padding/margin for the text clearance around the rail. Confirm the rail and marker sit on the right while trailing status/action remains on the left.

- [ ] **Step 3: Verify this slice**

Run:

```bash
rtk pnpm test:rtl
rtk pnpm lint
```

Expected: no violations in Home, Roadmap, or RoadmapDetail; remaining failures are confined to Tasks 4–5.

- [ ] **Step 4: Commit the learning-flow fixes**

```bash
rtk git add front/curve/src/pages/Home front/curve/src/pages/Roadmap front/curve/src/pages/RoadmapDetail
rtk git commit -m "fix(front): align roadmap flows for RTL"
```

---

### Task 4: Fix Tutor, Focus, and Profile Flow

**Files:**
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`
- Modify: `front/curve/src/pages/Tutor/components/SubjectTabs.tsx`
- Modify: `front/curve/src/pages/Focus/FocusPage.tsx`
- Modify: `front/curve/src/pages/Profile/ProfilePage.tsx`

**Interfaces:**
- Consumes: inherited RTL and logical fixed-container pattern from Task 2.
- Produces: RTL chat/settings layouts with explicit LTR timer and XP islands.

- [ ] **Step 1: Fix the Tutor composer and message flow**

Replace the fixed composer positioning with:

```tsx
position: 'fixed',
insetInlineStart: '50%',
transform: 'translateX(50%)',
```

Delete its `direction: 'rtl'`. Keep user and tutor message sides based on speaker semantics, but express their offsets/alignment with `marginInlineStart`, `marginInlineEnd`, `alignSelf: 'flex-start'`, or `alignSelf: 'flex-end'` as appropriate. Persian message text inherits RTL; any English-only identifier receives `dir="ltr"` on its smallest span.

- [ ] **Step 2: Isolate the Focus timer**

Replace the timer typography's `sx.direction` with:

```tsx
<Typography component="strong" dir="ltr" ...>
```

Keep the page title/actions in natural RTL order and retain centered timer geometry.

- [ ] **Step 3: Fix Profile centering, XP, and row alignment**

Replace the centered badge's physical anchor with:

```tsx
insetInlineStart: '50%',
transform: 'translateX(50%)',
```

Remove the ordinary `textAlign: 'right'` setting or change it to `start`. Replace both XP `sx.direction` declarations with `dir="ltr"` on the XP text only. Keep settings label/icon as leading content on the right and the chevron/action at inline-end on the left.

- [ ] **Step 4: Verify this slice**

Run:

```bash
rtk pnpm test:rtl
rtk pnpm lint
```

Expected: no violations in Tutor, Focus, or Profile; any remaining audit output belongs to Task 5.

- [ ] **Step 5: Commit the interactive-page fixes**

```bash
rtk git add front/curve/src/pages/Tutor front/curve/src/pages/Focus front/curve/src/pages/Profile
rtk git commit -m "fix(front): correct interactive pages RTL flow"
```

---

### Task 5: Fix Quiz, Result, and Notifications Flow

**Files:**
- Modify: `front/curve/src/pages/Quiz/QuizPage.tsx`
- Modify: `front/curve/src/pages/Result/ResultPage.tsx`
- Modify: `front/curve/src/pages/Notifications/NotificationsPage.tsx`

**Interfaces:**
- Consumes: inherited RTL and logical fixed-container pattern from Task 2.
- Produces: RTL answer/status layouts with narrowly scoped equation, score, clock, and time LTR islands.

- [ ] **Step 1: Correct Quiz layout without making the answer grid LTR**

Delete `direction: 'ltr'` from the answer grid and status row. Remove `textAlign: 'left'` from answer cards and use `textAlign: 'start'`. Put `dir="ltr"` only on equation text, Latin answer labels, and any fixed-format counter:

```tsx
<span dir="ltr">{answer.label}</span>
```

Replace the decorative circle and fixed footer positioning with logical declarations:

```tsx
insetInlineEnd: '-40px',
insetInlineStart: '50%',
transform: 'translateX(50%)',
```

Preserve visual sizes, colors, and animation state.

- [ ] **Step 2: Isolate Result score numerals**

Replace the score typography's `sx.direction` with `dir="ltr"`. Keep the surrounding Persian summary RTL and centered.

- [ ] **Step 3: Correct Notifications order and islands**

Replace clock, notification time, and status numeric `sx.direction` with `dir="ltr"` on those Typography elements. Delete `direction: 'ltr'` from the lock-action row so its buttons follow Persian RTL semantics; order its children in the DOM as leading action then trailing action. Keep centered lock-screen content centered.

- [ ] **Step 4: Reach a green source audit**

Run:

```bash
rtk pnpm test:rtl
rtk pnpm lint
```

Expected:

```text
RTL audit passed
```

Both commands exit `0`. If a direction-neutral exception is truly required, add only its exact `relative/path:line:rule` key to `allowlist` and document the geometry in the same commit; do not weaken a regex.

- [ ] **Step 5: Commit the assessment/status fixes**

```bash
rtk git add front/curve/src/pages/Quiz front/curve/src/pages/Result front/curve/src/pages/Notifications front/curve/scripts/rtl-audit.mjs
rtk git commit -m "fix(front): complete RTL assessment layouts"
```

---

### Task 6: Verify Every Route at Mobile and Desktop Widths

**Files:**
- Modify only if a rendered defect is found: `front/curve/src/pages/Splash/SplashPage.tsx`
- Modify only if a rendered defect is found: `front/curve/src/pages/Phone/PhonePage.tsx`
- Modify only if a rendered defect is found: `front/curve/src/pages/Otp/OtpPage.tsx`
- Modify only if a rendered defect is found: `front/curve/src/pages/Welcome/WelcomePage.tsx`
- Modify only if a rendered defect is found: `front/curve/src/layouts/AppLayout.tsx`
- Modify only if a rendered defect is found: `front/curve/src/layouts/AuthLayout.tsx`

**Interfaces:**
- Consumes: all implementation slices from Tasks 1–5 and the route paths declared in `front/curve/src/app/router.tsx`.
- Produces: verified build and rendered RTL behavior at `390×844` and `1440×900`.

- [ ] **Step 1: Run the complete static verification**

Run from `front/curve`:

```bash
rtk pnpm test:rtl
rtk pnpm lint
rtk pnpm build
```

Expected: all commands exit `0`; build output ends with Vite's successful build summary and creates `dist/`.

- [ ] **Step 2: Start the app for rendered verification**

Run:

```bash
rtk pnpm dev --host 127.0.0.1
```

Expected: Vite reports a local URL such as `http://127.0.0.1:5173/` and remains running while the browser checks execute.

- [ ] **Step 3: Inspect every route at `390×844`**

Read the actual path list from `src/app/router.tsx`, then visit each route. For every page, verify all of the following in the browser:

```text
document.documentElement.dir === "rtl"
getComputedStyle(document.body).direction === "rtl"
document.documentElement.scrollWidth <= document.documentElement.clientWidth
```

Also verify visually: Persian text starts on the right; leading icons and back controls are on the right; trailing actions are on the left; Home is the rightmost bottom-nav item; Profile is leftmost; roadmap rail is right; fixed composer/footer is centered; phone, OTP, equations, timers, clock, XP, score, and Latin labels retain their internal LTR order.

- [ ] **Step 4: Repeat overflow and fixed-element checks at `1440×900`**

Visit the same route list at desktop width. Confirm there is no horizontal overflow and app-shell, nav, toast, composer, and quiz footer remain centered within their intended max-width container rather than drifting to a viewport edge.

- [ ] **Step 5: Fix only defects demonstrated by the browser and rerun checks**

For each demonstrated defect, replace the smallest physical declaration with its logical equivalent or move `dir="ltr"` to the smallest content node. After each change run:

```bash
rtk pnpm test:rtl && rtk pnpm lint && rtk pnpm build
```

Expected: all commands exit `0`, and the affected route passes both viewport checks.

- [ ] **Step 6: Commit final verification fixes, if any**

```bash
rtk git add front/curve/src front/curve/scripts/rtl-audit.mjs front/curve/package.json
rtk git commit -m "fix(front): verify RTL across all routes"
```

Before committing, inspect `git diff --cached --stat` and unstage any file not required by this plan.

---

### Task 7: Final Regression Gate

**Files:**
- Verify: `front/curve/src/**/*.{ts,tsx,css}`
- Verify: `front/curve/scripts/rtl-audit.mjs`
- Verify: `front/curve/package.json`

**Interfaces:**
- Consumes: completed RTL implementation.
- Produces: final evidence that policy, lint, compilation, production bundling, route layout, and dirty-worktree boundaries are correct.

- [ ] **Step 1: Run final automated checks from a clean shell**

```bash
rtk pnpm test:rtl
rtk pnpm lint
rtk pnpm build
```

Expected: `RTL audit passed`; lint exits `0`; TypeScript and Vite build exit `0`.

- [ ] **Step 2: Review the final diff boundary**

```bash
rtk git status --short
rtk git diff --stat
rtk git diff -- front/curve
```

Expected: no backend changes and no unrelated cleanup. Pre-existing user modifications remain intact; every new edit maps to the direction contract or its regression verification.

- [ ] **Step 3: Record the handoff evidence**

Report the exact commands run, their exit status, all browser viewport sizes and routes checked, and any pre-existing unrelated dirty files left untouched. Do not claim completion unless the automated checks and rendered route audit are green.
