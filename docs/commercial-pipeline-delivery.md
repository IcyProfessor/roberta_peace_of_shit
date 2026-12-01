# Commercial pipeline delivery — 2026-12-01

Implemented within `scripts/sync_commercial_catalog.py`,
`scripts/update_commercial_catalog.py`, the new
`scripts/commercial_source_parser.py`, and pipeline tests/docs/artifacts.
No runtime, storage, schema or working commercial catalog edits were made by
this work unit. No commits, checkout actions or purchases were performed.

The completed ordinary public HTTP capture at `2026-12-01T15:03:28Z`
returned all seven source pages. It persisted 85 international cards and 255
Russian price observations across pages, with 51 promotion, 9 payment and 3
matcapital evidence records. The candidate contains the original eight
diagnostics plus 340 new observations, zero offers, and publication disabled.
Candidate SHA-256:
`5399d61a9b058886753adcd60b78ec3c0a5a2d42e3003db291f80b3f5e01823c`.

Examples preserved as diagnostics: international `Классный`, grade 2,
`$920`, and grade 8, `$1200`; Russian `Базовый`, grade 8, `24000 RUB`,
and `Классный`, grade 8, `85000 RUB`. Source locators, raw evidence,
unknown applicability fields and original promotional end dates are retained.
The public CMS still advertises White Friday material whose end timestamp is
`2026-11-27T20:59:00Z`; these records are explicitly expired. Nothing in this
refresh proves a customer's payable price, current discount or financing
schedule.

The fetcher no longer silently truncates international HTML at 10 MB. It
rejects responses over 25 MB, records bounded retry failures, and returns a
nonzero refresh exit for failed sources. Parser errors are visible in the
manifest. Refresh never mutates the working catalog or synthetic fixture,
enables publication, or renews existing verification dates.

The installer supports `--dry-run`, a pinned `--expected-sha256`, an exclusive
publication lock, unique staged files, exact prior snapshots, a prepared
journal, and a successful-install log written after atomic replacement.
Validation, hash mismatch, concurrent lock and simulated Windows rename
failure paths are covered offline. A crash or I/O error after replacement
but before the success log can leave a prepared-only journal entry; reconcile
the actual catalog hash against that entry before retrying. Do not remove a
publication lock while its owning process is active.

Commands and actual results:

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/sync_commercial_catalog.py
# exit 0; 7 sources, 85 international cards, 255 Russian observations,
# 63 terms, errors=[] (an earlier run returned exit 1 for TLS EOF failures)

.\.venv\Scripts\python.exe -X utf8 scripts/update_commercial_catalog.py `
  --candidate reports/commercial/candidate_catalog.json --dry-run
# exit 0; candidate validates, 340 observations added, no active collection changes

.\.venv\Scripts\python.exe -X utf8 -m pytest -q `
  tests/test_commercial_source_pipeline.py tests/test_commercial_catalog_v2.py `
  tests/test_school_catalog.py
# 68 passed in 2.51s

.\.venv\Scripts\python.exe -X utf8 -m py_compile `
  scripts/commercial_source_parser.py scripts/sync_commercial_catalog.py `
  scripts/update_commercial_catalog.py
# exit 0

.\.venv\Scripts\python.exe -X utf8 -m pytest -q
# collection failed: tests/test_v21_rescue_regressions.py imports
# _handoff_consent_evidence, currently absent from the concurrently edited
# app/agent/runtime.py; runtime is coordinator-owned and was left untouched
```

`git diff --check` passed for the pipeline edits. A secret-pattern scan of the
changed scripts, docs, manifest and structured artifacts reported no matches.
The exact HTML files are ordinary public-page captures; no customer histories,
Telegram sessions, account credentials or private sources were collected.

Refresh, review, exact-byte publication and Windows daily scheduling commands
are in `docs/commercial-source-pipeline.md`. Scheduling and live publication
were documented, not installed or enabled.
