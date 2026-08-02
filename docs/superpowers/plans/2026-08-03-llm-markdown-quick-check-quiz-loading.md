# LLM Markdown, Quick Check, and Quiz Loading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Safely render LLM-owned frontend text as Markdown, fix numeric quick-check answer keys, and guarantee a visible Quiz loading state while its API request is pending.

**Architecture:** Add one shared Markdown boundary and use it only at student-visible LLM data call sites. Normalize quick-check answer keys in a pure helper, while keeping Quiz request state explicit and independent from loaded data.

**Tech Stack:** React 19, TypeScript 6, MUI 9, Vite 8, `react-markdown`, `remark-gfm`, pnpm.

## Global Constraints

- Do not enable raw HTML in Markdown.
- Keep user-authored messages and application-owned labels as plain text.
- Preserve existing layouts and component colors.
- Do not change backend prompts or API response shapes.
- Per user instruction, do not add automated tests for this change.
- Verify with lint and the production build.

---

### Task 1: Shared Markdown Rendering Boundary

**Files:**
- Modify: `front/curve/package.json`
- Modify: `front/curve/pnpm-lock.yaml`
- Create: `front/curve/src/shared/components/MarkdownText.tsx`
- Modify: `front/curve/src/shared/components/index.ts`

**Interfaces:**
- Produces: `MarkdownText({ children, variant?, color?, sx?, component? })`, where `children` is a string and `variant` is `body | compact | heading | inline`.

- [ ] **Step 1: Install Markdown dependencies**

Run: `pnpm add react-markdown remark-gfm`

- [ ] **Step 2: Implement the shared renderer**

Use `ReactMarkdown` with `remarkPlugins={[remarkGfm]}` and MUI-backed component mappings. Keep raw HTML disabled by omitting `rehype-raw`. Normalize margins inside the wrapper and apply `dir="auto"` to text blocks. Inline mode must avoid outer paragraph spacing so it can replace existing headings and button labels without changing layout.

```tsx
<ReactMarkdown
  remarkPlugins={[remarkGfm]}
  components={{
    p: ({ children }) => <Typography component="p">{children}</Typography>,
    a: ({ href, children }) => <Link href={href} target="_blank" rel="noreferrer">{children}</Link>,
  }}
>
  {children}
</ReactMarkdown>
```

- [ ] **Step 3: Export the component from the shared barrel**

Add `export { MarkdownText } from './MarkdownText'`.

- [ ] **Step 4: Commit the shared boundary**

```bash
git add front/curve/package.json front/curve/pnpm-lock.yaml front/curve/src/shared/components/MarkdownText.tsx front/curve/src/shared/components/index.ts
git commit -m "feat: add safe markdown renderer for llm text"
```

### Task 2: Lesson Markdown and Quick-Check Correctness

**Files:**
- Create: `front/curve/src/pages/Lesson/quickCheck.ts`
- Modify: `front/curve/src/pages/Lesson/LessonPage.tsx`

**Interfaces:**
- Consumes: `MarkdownText` from Task 1.
- Produces: `resolveQuickCheckCorrectIndex(data: Record<string, unknown>, options: string[]): number`.

- [ ] **Step 1: Implement answer-key normalization**

Read `correct_index` first when it is an in-range integer. Otherwise normalize `correct_option`, `correct_answer`, or `answer` and retain marker/text matching for legacy payloads.

```ts
export function resolveQuickCheckCorrectIndex(data: Record<string, unknown>, options: string[]): number {
  const index = data.correct_index
  if (Number.isInteger(index) && Number(index) >= 0 && Number(index) < options.length) return Number(index)
  return resolveLegacyAnswer(options, data.correct_option ?? data.correct_answer ?? data.answer)
}
```

- [ ] **Step 2: Render lesson-owned LLM strings with Markdown**

Replace plain rendering for lesson title, short introduction, step headers/explanations, formula values, worked-example strings, mistakes/corrections, quick-check question/options/explanation, suggested retrieval queries, and next-action label. Keep source metadata and fixed UI labels plain.

- [ ] **Step 3: Use normalized quick-check index**

Replace the local `pick(...correct_option, answer)` resolution with `resolveQuickCheckCorrectIndex(data, options)`. Preserve the current retry behavior and visual states.

- [ ] **Step 4: Commit lesson changes**

```bash
git add front/curve/src/pages/Lesson/quickCheck.ts front/curve/src/pages/Lesson/LessonPage.tsx
git commit -m "fix: render lesson markdown and grade quick checks"
```

### Task 3: Tutor and Generated Quiz Markdown

**Files:**
- Modify: `front/curve/src/pages/Tutor/TutorPage.tsx`
- Modify: `front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx`
- Modify: `front/curve/src/pages/Quiz/QuizPage.tsx`

**Interfaces:**
- Consumes: `MarkdownText` from Task 1.

- [ ] **Step 1: Render AI chat only as Markdown**

Use `MarkdownText` for `m.text` only when `m.author === 'ai'`, including streamed partial content. Continue rendering user messages with the existing `Typography` path. Render LLM-generated suggestion title and closing line through the same boundary.

- [ ] **Step 2: Render quiz content as Markdown**

Use compact/heading variants for generated question text and options, and the body variant for the generated explanation. Keep counters, answer-state labels, and button copy plain.

- [ ] **Step 3: Commit tutor and quiz Markdown changes**

```bash
git add front/curve/src/pages/Tutor/TutorPage.tsx front/curve/src/pages/Tutor/components/RoadmapSuggestionCard.tsx front/curve/src/pages/Quiz/QuizPage.tsx
git commit -m "feat: render tutor and quiz llm markdown"
```

### Task 4: Roadmap and Adaptive-Learning Markdown

**Files:**
- Modify: `front/curve/src/pages/Roadmap/components/RoadmapCard.tsx`
- Modify: `front/curve/src/pages/RoadmapDetail/RoadmapDetailPage.tsx`
- Modify: `front/curve/src/pages/RoadmapDetail/components/RoadStep.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/DiagnosticPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/RoadmapReviewPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/AdaptationReviewPage.tsx`
- Modify: `front/curve/src/pages/AdaptiveLearning/components/LessonStageCard.tsx`

**Interfaces:**
- Consumes: `MarkdownText` from Task 1.

- [ ] **Step 1: Render generated roadmap strings**

Use inline or compact Markdown for generated roadmap titles, summaries, node titles/descriptions/goals, and generated next-action text. Do not convert source/book metadata or progress labels.

- [ ] **Step 2: Render diagnostic and preview strings**

Render generated diagnostic prompts/options and adaptive roadmap learning objectives with Markdown, preserving radio/button semantics.

- [ ] **Step 3: Render adaptive lesson and proposal strings**

Render stage headers, explanations, examples, summaries, question prompts/options, help text, generated operation titles, and operation reasons. Keep fixed stage labels and time deltas plain.

- [ ] **Step 4: Commit adaptive and roadmap changes**

```bash
git add front/curve/src/pages/Roadmap front/curve/src/pages/RoadmapDetail front/curve/src/pages/AdaptiveLearning
git commit -m "feat: render roadmap and adaptive llm markdown"
```

### Task 5: Guaranteed Quiz Loading State and Verification

**Files:**
- Modify: `front/curve/src/pages/Quiz/QuizPage.tsx`

**Interfaces:**
- Keeps existing `Phase = 'loading' | 'ready' | 'error' | 'prompt' | 'empty'` contract.

- [ ] **Step 1: Make the pending request shell unconditional**

Return the loading shell before other non-ready branches whenever `phase === 'loading'`. Give it `minHeight` and render `GeneratingLoader` directly so it is visible even when no quiz data exists. Leave prompt behavior only for URLs that lack request parameters.

```tsx
if (phase === 'loading') {
  return <QuizLoadingShell onBack={() => nav(-1)} />
}
```

- [ ] **Step 2: Preserve loading through retry lifecycle**

Ensure `load()` sets `phase` to `loading` synchronously before clearing request state, and changes phase only after success, empty response, or error.

- [ ] **Step 3: Run frontend verification**

Run: `pnpm lint`

Expected: exit code 0 with no new lint errors.

Run: `pnpm build`

Expected: TypeScript and Vite production build exit code 0.

- [ ] **Step 4: Inspect the scoped diff**

Run: `git diff --check` and `git status --short`. Confirm unrelated pre-existing changes are untouched.

- [ ] **Step 5: Commit loading fix**

```bash
git add front/curve/src/pages/Quiz/QuizPage.tsx
git commit -m "fix: keep quiz loading state visible"
```
