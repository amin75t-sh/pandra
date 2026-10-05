# Final whole-branch fix report

Branch feat/final-exam-bank. Commits: c3f8ff1 (1,2), 57b7fc7 (3), 2c0f660 (4), 390c65a (5), 15bbc23 (6), 2a7d608 (7).

## 1. Field validation
- backend/app/services/final_exam_publish.py: `exam_field_errors`, `question_field_errors` (refs via `TextbookRef.model_validate`, bool values rejected, JSON strings parsed; tracks non-empty subset of TRACKS; duration int > 0 and not bool; total_score finite > 0; max_score rule kept). Called from new `FinalExamView.validate` and `FinalExamQuestionView.validate`; `publish_exam` re-checks every question's refs and the exam's tracks/duration/total_score (PublishError, Persian).
- Tests (backend/tests/test_final_exam_admin.py): validators reject `[{"page":4}]`, bool page, `[1]`, `["Riazi"]`, `[]`, duration 0, total nan/0 (+inf, bool, None); accept good values; publish refuses invalid stored refs and bad exam fields; views call the validators.
## 2. Restore
- `restore_exam` (archived -> published) with shared `_check_no_published_twin` used by publish and restore; docstring fixed; «بازگردانی» action through `_apply`, verb "restore", in `actions`.
- Tests: restore works; draft/published refused; clash refused.
## 3. Preview math
- final_exam_preview.py: `$$..$$` then `$..$` lifted to `@@MATHn@@`, rendered with `katex.renderToString({throwOnError:false, displayMode})`, marked + DOMPurify, substituted back; auto-render removed. `\$` stays literal. JS logic spot-checked with node.
- KaTeX pinned to 0.18.4 (the app's ^0.18.4; cdnjs has it, HTTP 200). SRI sha384 + crossorigin=anonymous added to all four CDN tags (katex css/js 0.18.4, marked 12.0.2, dompurify 3.1.6), hashes computed from downloaded files with curl + openssl.
- Tests: no renderMathInElement/auto-render, extraction precedes marked.parse, SRI present; body `$a\%b$ ... \~ ... $$x_1 * y_2$$` round-trips through the embedded JSON unchanged.
## 4. Backfill
- backend/scripts/backfill_final_exam_entitlement.py: dry-run default, `--apply` writes; adds only `final_exam.open` copied from plan; active = status active and ends_at > now. NOT run against any DB.
- backend/tests/test_final_exam_backfill.py (5 tests, in-memory sqlite): adds, leaves existing, skips expired/non-active/plans without key, second run no-op, dry-run writes nothing.
## 5. Home
- HomePage.tsx: `<FinalExamCard />` added in the `empty` (no roadmap) state, one card. The `error` state is not a no-roadmap state, left alone. tsc -b clean; oxlint: warnings only (pre-existing router.tsx), no errors; api-mapping-check passed (60 assertions).
## 6. to_number
- math.isfinite guard; nan/inf/-inf string and float cases added (5 failed before, 26 pass after).
## 7. Spec
- tracks in uniqueness key; figures path `<OUTPUT_DIR>/final_exam_figures/<exam_id>/` (ai/output by default, FINAL_EXAM_FIGURES_DIR overrides); reopen-of-paid-exam skips check; restore action + validation noted; backfill by a human before FINAL_EXAM_ENABLED; home-empty-state card. Committed with `git add -f`.

## Final test run
`venv/bin/python -m pytest backend/tests/test_final_exam_*.py backend/tests/test_admin_panel.py backend/tests/test_billing_admin.py backend/tests/test_billing_route_coverage.py -q`
-> only the known env-dependent test_no_admin_routes_exist_unclassified fails; everything else passes (see summary line in chat).

## Deviations
- Spec statement on the reopen rule was written as ruled; I did not re-verify it against service code.
- None otherwise.
