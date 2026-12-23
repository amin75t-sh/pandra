# Primary V2 — operations, rollout and rollback

This document covers the independent Primary Education (grades 3–6) V2 stack.
All switches live in the backend `Settings` and are read by both the API and the
worker; changing them requires restarting both services together.

## Feature flags (all off by default)

```
PRIMARY_V2_ENABLED=false
PRIMARY_V2_RELEASE=""
PRIMARY_V2_GRADES=""
PRIMARY_V2_USER_IDS=""
PRIMARY_V2_LEARNING_ENABLED=false
# Optional override for isolated V2 output root (defaults to ai/output/primary_v2)
PRIMARY_V2_OUTPUT_ROOT=""
```

- Only `*` in `PRIMARY_V2_USER_IDS` grants all authenticated users; an empty
  list grants nobody. `PRIMARY_V2_GRADES` is a comma list of `3,4,5,6`.
- `PRIMARY_V2_LEARNING_ENABLED` gates catalog/roadmap/adaptive/quiz learning
  features separately from tutor chat.
- V1 data (`ai/output/chroma_db`, `chunks_clean.jsonl`, embeddings and high
  school prompts/retrieval) is never modified by V2. V2 writes only under
  `ai/output/primary_v2/`.

## Offline pipeline (default: free, no network)

```bash
python3 -m ai.cli.primary_v2 inspect --codes 306,405,503,607
python3 -m ai.cli.primary_v2 scan --codes 306,405,503,607 --run-id pilot-1
python3 -m ai.cli.primary_v2 estimate --run-id pilot-1
python3 -m ai.cli.primary_v2 extract --run-id pilot-1      # offline, 0 provider calls
python3 -m ai.cli.primary_v2 build --run-id pilot-1        # cache-only unless --allow-remote
python3 -m ai.cli.primary_v2 verify --run-id pilot-1
python3 -m ai.cli.primary_v2 seal --run-id pilot-1         # atomic move to releases/<id>; does not activate
```

Paid OCR/embedding requires explicit `--allow-remote --max-requests N`; results
are cached by file hash/page/region/model/prompt version so replay costs 0 calls.
Build output lives in `staging/<id>/` until `seal` moves it atomically to
`releases/<id>/`; an existing release is never overwritten.

## Release health check

```bash
python3 -m backend.scripts.check_primary_release --release "$RELEASE_ID"
```

It verifies hashes, SQLite/Chroma integrity, parent/figure links, API/worker
release agreement (`--api-release`/`--worker-release` or env), coverage
(no missing/duplicated pages, no broken links, no unresolved review/error pages
in a published title), figure boxes and at least one searchable unit per book.

## Evaluation reports

```bash
python3 -m backend.scripts.eval_primary_v2 baseline --snapshot SNAPSHOT --run-id RUN
python3 -m backend.scripts.eval_primary_v2 compare --release RELEASE --run-id RUN
python3 -m backend.scripts.eval_primary_v2 report --run-id RUN
```

Reports are written under `ai/output/primary_v2/reports/<run_id>/` (`baseline`,
`metrics`, `failures`, `costs`, `coverage`, `rollback.md`, `summary.md`).
Gate G0–G2 failure keeps `expansion_allowed=false` and blocks widening the wave.

## Rollout order

1. Internal allowlist (`PRIMARY_V2_USER_IDS=<ids>`, one grade in
   `PRIMARY_V2_GRADES`), tutor only (`PRIMARY_V2_LEARNING_ENABLED=false`).
2. Pilot titles 306/405/503/607 → 20 books → 30 books, only after G0–G5 pass
   for the wave. Activate a new release by changing `PRIMARY_V2_RELEASE` and
   restarting API + worker together; keep the previous release directory.
3. Enable learning only after its own gates pass.

## Rollback

1. Set `PRIMARY_V2_ENABLED=false` and `PRIMARY_V2_LEARNING_ENABLED=false` in
   both API and worker, then restart both. In-flight V2 requests fail closed and
   V1 requests are unaffected.
2. Keep the previous release directory for history; do not delete data and do
   not roll back the database schema (columns are additive and nullable).
3. Pending V2 generation jobs are failed by the worker on scope/flag re-check
   with a single refund; do not migrate old jobs onto a new release.
4. Verify: V1 baseline fingerprint unchanged, V1 catalog/tutor/roadmaps still
   work, primary history remains readable (`GET /api/app/tutor/sessions`), no
   double charges and zero pending charges.
5. For a single bad release, restore the previous healthy id in
   `PRIMARY_V2_RELEASE` after checking its health.

## Known limitations in this delivery

- Paid OCR/vision/embedding providers were not configured in the local build
  environment; OCR/extract/build/eval ran offline with zero provider calls or
  fixture embedders. Real G2/G3 acceptance numbers are therefore not yet
  measured.
- The pilot scan flagged review pages (multi-column/fraction heuristics) and
  pending OCR regions; G1 for a published release stays blocked until those are
  resolved and `qa.json` shows zero unresolved review pages.
- Browser-side manual checks (RTL, light/dark schemes, 360/1280 widths) were
  not executed in this CLI environment; unit tests and production build pass.
