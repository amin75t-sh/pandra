# LLM Markdown, Quick Check, and Quiz Loading Design

## Goal

Improve three related frontend behaviors:

1. Render every student-visible string produced by an LLM as Markdown.
2. Correctly identify the answer in the lesson page's quick check.
3. Show a visible loading state on `/app/quiz` for the full lifetime of the quiz API request.

## Scope

The Markdown change covers LLM-owned content rendered in:

- textbook lessons, including introductions, lesson steps, formulas, examples, mistakes, quick checks, and explanations;
- AI tutor replies and their LLM-generated closing text;
- generated quiz questions, options, and explanations;
- adaptive-learning lesson stages, options, hints, and simpler explanations.

Application-owned labels, navigation text, error messages, source metadata, and user-authored chat messages remain plain text.

## Architecture

### Shared Markdown renderer

Add a small shared `MarkdownText` component backed by `react-markdown` and `remark-gfm`. The component owns consistent RTL-aware typography and spacing for paragraphs, headings, lists, inline code, fenced code, links, blockquotes, and tables.

Raw HTML is not enabled. Links use safe browser behavior. Call sites can select an existing visual variant such as body, compact, heading, or inline while Markdown parsing remains centralized.

### Quick-check answer normalization

Move quick-check correctness resolution into a pure helper. It accepts the current legacy forms (`correct_option`, `correct_answer`, and `answer`) and the numeric `correct_index` form used by generated quizzes. A valid numeric index takes priority; legacy marker/text matching remains as a compatibility fallback. Invalid values resolve to no highlighted answer rather than falsely marking an option correct.

### Quiz loading lifecycle

The Quiz page starts in an explicit loading phase whenever it has the parameters required to request a quiz. A dedicated, immediately visible loading shell remains mounted until the request either succeeds, returns an empty quiz, or fails. Starting a retry resets the page to the same loading state.

The loading UI does not depend on previously loaded quiz data, animation completion, or API response content. Existing prompt behavior remains for genuinely incomplete URLs that cannot issue an API request.

## Data Flow

LLM string → existing API mapping → `MarkdownText` → safe React elements.

Quick-check payload → normalized correct index → selected/correct/incorrect visual state.

Quiz navigation → loading phase → API request → ready, empty, or error phase.

## Error and Safety Behavior

- Markdown raw HTML is treated as text rather than injected into the DOM.
- Malformed Markdown still renders as readable text.
- An invalid quick-check answer key never causes every option to be presented as correct.
- Quiz API errors replace the loader with the existing retry state.
- A retry shows the loader again immediately.

## Testing

Use test-driven development for the behavior changes:

- a failing unit test proves `correct_index` selects the expected quick-check option;
- Markdown rendering tests cover headings/emphasis/lists and verify raw HTML is not injected;
- Quiz page tests verify that loading is visible while the request is pending and disappears on success or error;
- existing lint, typecheck, and production build remain green.

## Non-goals

- Changing backend prompts or LLM output formats.
- Rendering user-authored chat messages as Markdown.
- Redesigning lesson, tutor, adaptive-learning, or quiz layouts.
- Adding mathematical TeX rendering beyond standard Markdown in this change.
