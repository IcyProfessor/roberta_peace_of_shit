# EdPalm MVP delivery

Latest private-delivery QA: `.venv\Scripts\python.exe -m pytest -q` — **217 passed in 9.61s**, independently executed with a 60-second test-run limit. Includes six timeout/new-input regressions. Target test chat reset verified read-only with zero rows in all six tables; database integrity is OK. Runtime assets are included in private Git candidates; secrets, sessions, databases and raw sources are excluded. No push was performed. Earlier numerical-price blocking descriptions are historical; current runtime passes model price/URL answers through its remaining privacy filter. Live model reliability is not established by this offline result.

Handoff integration verification (2026-11-25): `.venv\Scripts\python.exe -m pytest -q` → **202 passed in 12.91s** after all integration changes. System `python -m pytest -q` failed because that interpreter has no pytest. Added 14 fake integration cases for configured recipient/ID normalization, username mismatch, strict consent, summary bounds, definite versus uncertain failure, duplicate transfer, manager exclusion and one notification/acknowledgement followed by pause. Existing guards remain covered by the full suite. See [handoff integration and limits](handoff-integration.md). No live send, process restart, `.env` access or schema migration was performed by this integration agent. Operator restart is still required for running code to adopt the change.

Implemented in the existing project with the existing Telethon session path and OpenAI SDK. The READY bundle was unpacked into root, preserving `.env`, `anon.session`, and existing MVP documentation. No Telegram connection was made during implementation. The user override makes an empty allowlist accept every incoming private contact; groups, outgoing events and blank messages are filtered.

Components: environment configuration; persistent SQLite message ledger, history, family state, separate child/service entities and handoff records; per-contact debounce/revision coordination; asynchronous tool loop; FTS5 playbook retrieval and separate approved product catalog; Telethon import-safe entrypoint, read delay, typing action, OS session lock and cancellation cleanup. The prompt uses a warm feminine consultant voice without an unsolicited automation introduction or fabricated employee biography.

Knowledge rebuild command: `.venv\Scripts\python.exe scripts/build_playbook.py`.
Actual output: `Wrote 208 detailed + 108 overview records; 27 topics`.

Dependencies: `.venv\Scripts\python.exe -m pip install pytest pytest-asyncio`; both were already installed (pytest 9.2.0, pytest-asyncio 1.5.0).

Verification command: `.venv\Scripts\python.exe -m pytest -q`.
Initial result: 85 passed, 1 failed (unstable child ordering). Fixed explicit `ORDER BY id`, added a staged context/local-handoff integration test, and strengthened A03/A11/A14 tests per QA review. Final result: **88 passed**. A01–A15 each have named tests; 33 T/M scenarios have scripted runtime-contract coverage. `git check-ignore .env anon.session` confirmed both are ignored. No secrets were printed or committed.

Exactly one live synthetic API request was performed:
`.venv\Scripts\python.exe scripts/smoke_llm.py`

Result: `{"model":"gpt-6-sol","endpoint":"chat.completions","success":true,"native_tool_calls":true,"finish_reason":"tool_calls"}`.
No reasoning setting was supplied; output budget was 80 tokens; SDK retries disabled. No customer history or school source documents were sent. Responses API was not additionally exercised because the selected chat/tool interface succeeded.

Fallback: unsupported native tools (400/404/422) switch to a documented JSON action protocol. Transient timeouts, connection errors, 429 and 5xx have bounded retries. Failed generation preserves input. An interrupted/failed send is recorded `uncertain`, excluded from delivered history and automatic retry, with source rows retained for operator investigation. Confirmed handoff pauses replies; unconfigured handoff records locally and explicitly says no live notification was made.

Limitations and remaining acceptance risks:

- The 33 T/M scripted dialogue cases exercise retrieval/tool/history isolation contracts, not the semantic quality of live model decisions. They do not establish full conversational competence or every expected behavior in `evals/dialogues.jsonl`. Family updates and consent receive separate focused tests.
- Russian retrieval uses prefix normalization and domain expansion rather than a full morphological analyser. Topic-filter coverage and sample paraphrase hits are tested; relevance across every paraphrase is not established.
- At the user's request, monetary and URL answer suppression has been removed. Final model answers are not replaced by a price-verification fallback. Catalog tools still provide observed prices, null conflicting values, source metadata and limits without raw audit evidence. Model factual accuracy remains an evaluation concern; Python no longer validates monetary claims. Existing common-secret-request and internal-reference filters remain.
- A notification already in flight cannot be withdrawn when a new client message arrives. Revision is checked before the external call; notification completion remains durably recorded. Context tools are staged until generation finishes, but multiple staged updates are separate transactions.
- LLM failure stops that chat worker with a durable buffer and metadata-only error; the next incoming message or process restart recovers it. There is no operator UI or automatic infinite retry.
- Initial acceptance used fake Telegram clients. Later the account was authorized in a real connection, and a user-authorized manager handoff was reconciled after confirmed real delivery (message receipt 108). Read-receipt/typing UI behavior and overall live reliability remain incompletely verified; this is not a general live-delivery acceptance claim.
- Update 2026-11-25: the user authorized importing public website tariffs. The catalog now has 43 grade/variant records with source evidence, 37 nonconflicting USD/year prices and six conflicting prices left unknown. Academic year remains unknown. See `docs/website-catalog.md` for mapping, discrepancies and refresh instructions. Schedules, checkout URLs, school regulations and approved handoff recipient still require verification. No CRM, payment operation or production-readiness claim.

Conversational update: removed the prompt's opening-phrase examples and repeated «Поняла вас» technical fallbacks. Added guidance to answer substantively, avoid copying playbook phrasing and preserve refusal without unnecessary follow-up. One successful real synthetic style check used `gpt-6-sol`, without a high-reasoning option; an earlier terminal-based attempt had Cyrillic encoding corruption and was not a valid style test (two paid calls total for this update). This is a single style example, not full real-model acceptance. Prompt and catalog changes require restarting the running transport.

Historical website integration verification: **188 passed in 11.84s**, including the then-active price suppression. Those monetary-blocking semantics have since been removed at the user's request; they are not current behavior.

Latest independent verification after removing price suppression: `.venv\Scripts\python.exe -m pytest -q` — **211 passed in 11.14s**. Tests verify grade-9 retrieved values 360/3500, null conflicts, projection and model-answer pass-through; they do not verify real-model factual accuracy.

Latency defaults: zero transient retries, 45-second individual request timeout, 60-second budget for `runtime.generate()` and 12-second typing cap. The generation budget is not an end-to-end deadline: read, typing setup, commit/handoff and Telegram delivery lie outside it. On timeout inputs remain buffered, no reply is sent and there is no automatic retry; a subsequent incoming message or recovery/restart can resume processing. Metadata-only timing/token logs are enabled.

One real synthetic grade-9 runtime campaign via `scripts/check_grade9_reply.py` used the configured `gpt-6-sol`, no retries, at most three steps and no Telegram or customer data. It timed out after **60.03 seconds**, producing no final answer. This is a failed real-operation check, not a successful demonstration of faster or accurate tariff replies. No repeated paid campaign was run.

Follow-up read ordering: transport now supplies an awaited batch read callback after debounce and before typing/generation. A revision change during acknowledgement causes a new debounce/snapshot. Optional acknowledgement errors are logged without stopping the reply; a failed Telegram read acknowledgement therefore cannot guarantee the visible read receipt. Independent combined-suite verification: `.venv\Scripts\python.exe -m pytest -q` — **211 passed in 16.58s**, using synthetic LLM/Telegram clients without network calls. Multipart Telegram replies and model-initiated live website browsing are not implemented by these fixes.
