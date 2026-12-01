# Commercial Source Pipeline

This pipeline audits public pages and prepares a review candidate. It does not
log in, execute page JavaScript, submit forms, open checkout, buy anything, or
publish prices automatically. A public amount is evidence only until a human
review confirms the complete offer scope.

## Refresh

Run from the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/sync_commercial_catalog.py
```

The refresh writes exact HTML captures under `reports/commercial/captures/`
(content-addressed by SHA-256), `raw_captures_manifest.json`, parsed cards,
structured terms evidence, `catalog_diff.json`, `candidate_catalog.json`, and
`source_audit.md`. A failed URL is recorded with all retry errors and causes a
nonzero exit code. A candidate may still be inspected, but it must not be
published until the failed or incomplete evidence is resolved.

The Russian storefront's Next Flight `byClass`, `flatPrice`, and `giaPrice`
objects are parsed as observations. International cards preserve the tab,
panel, card, name, description, service, price, and source locators. A dollar
symbol is not treated as an ISO currency. Missing academic year, duration,
complete services, contract/provider, eligibility, or payment schedule remains
unknown. Promotion and payment claims retain their source quote and observed
dates; an expired promotion is never treated as current. No amount is
`quote_eligible` in this refresh.

## Review and diff

Inspect the candidate and evidence before publication. A dry run validates the
full catalog and prints a semantic collection diff without changing the
working catalog:

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/update_commercial_catalog.py `
  --candidate reports/commercial/candidate_catalog.json --dry-run
```

The operator must verify the school-approved source, year, currency, tariff
composition, service scope, contract, eligibility, promotions, payment plan,
validity and revalidation policy. Re-fetching a page does not renew an
existing offer's `verified_at` value.

## Atomic publication

After review, compute and pin the exact candidate bytes. The installer validates
both candidate and current catalog, rejects synthetic fixtures, takes an exact
prior snapshot, writes a publication journal, and replaces the catalog with an
on-volume atomic rename. A publication lock prevents concurrent installers.

```powershell
$candidate = 'reports/commercial/candidate_catalog.json'
$hash = (Get-FileHash $candidate -Algorithm SHA256).Hash.ToLowerInvariant()
.\.venv\Scripts\python.exe -X utf8 scripts/update_commercial_catalog.py `
  --candidate $candidate --expected-sha256 $hash `
  --note 'Reviewed source owner, year, scope, eligibility and validity'
```

Backups and append-only records are kept in
`knowledge/commercial/commercial_catalog_history/` when publishing the default
catalog. Do not hand-edit `catalog.json`; a failed validation or replacement
leaves it unchanged. The runtime remains fail-closed when publication is
disabled or an offer is stale/incomplete.

## Windows Task Scheduler

Create a task that runs once daily under the service account that owns the
working directory. Use `powershell.exe` as the program and pass an argument
similar to:

```powershell
-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command `
  "Set-Location 'D:\path\to\telegram-agent-club'; `
   & '.\.venv\Scripts\python.exe' '-X' 'utf8' 'scripts\sync_commercial_catalog.py' `
   *> 'reports\commercial\scheduler-last.log'"
```

Use a daily trigger, stop the task after 30 minutes, and do not enable
overlapping runs. The scheduled task only refreshes evidence and candidate
files. Keep publication as a separate reviewed operator action; there is no
automatic install step in the schedule. Restrict the task account's network
access to the public URLs and its write access to the repository reports
directory where possible. Never put API keys, Telegram sessions, customer
data, or checkout credentials in the task arguments or logs.

## Example evidence

The December 1, 2026 15:03 UTC refresh fetched all seven public pages successfully:
85 international cards, 255 Russian price observations, and 63 term records.
The international page produced
cards such as grade 2 `Классный` at `$920.00` and grade 8 `Классный` at
`$1,200.00`; the symbol remains currency-unknown and the records remain
non-quotable. The Russian homepage exposed grade price maps in Next Flight,
including `Базовый` grade 8 at `24,000 RUB` and `Классный` grade 8 at
`85,000 RUB`; the academic year, complete contractual scope and eligibility
remain unresolved. An earlier run had TLS EOF errors; bounded retries resolved
them on the completed capture. See the latest manifest for actual per-URL
hashes, response sizes, retry diagnostics and capture paths. The working
catalog and synthetic fixture were not changed or published.
