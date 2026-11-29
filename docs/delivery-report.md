# EdPalm MVP delivery

## Live verification update (2026-11-29)

- Launch dependency repair: the project `.venv` was missing `numpy` and `requests`, required by the V2 retrieval import chain. Added `numpy==2.2.6` and `requests==2.34.2` to root `requirements.in` and installed both in `.venv`. Verified `import app.telegram.transport`, `RagV2()` initialization and local FTS search (2 results) using `.venv\Scripts\python.exe`. These checks made no Telegram connection and do not establish full test-suite or live-dialogue acceptance.

- Added the separately supplied embedding credential to the ignored local `.env` as `EMBEDDING_API_KEY`; the secret value is not recorded in Git, logs, or this report. Because it was pasted into the conversation, rotate it with the provider after this check.
- `python -X utf8 -m scripts.probe_embedding_routes` — both configured route checks returned HTTP 200 for `text-embedding-3-large`, one vector each, dimension 3072, on the index route `https://api.a6api.vip/v1`.
- `python -X utf8 -m scripts.live_rag_smoke` — **passed**: real embedding call, actual `vector` retrieval with Top-8 (IDs LF001, SA014, LF012, PR001, LF002, SA001, PR016, LF003), then a real `gpt-6-astra` response using the retrieval context. This was one synthetic stable-knowledge question, not an accuracy evaluation.
- `python -X utf8 -m pytest -q` — **336 passed in 29.60s**. Lab: `python -X utf8 -m pytest tests -q` from `EdPalm_RAG_Lab/EdPalm_RAG_Lab` — **87 passed in 14.79s**, two dependency warnings. Package validator passed: 109 chunks, 69 cases not yet evaluated, eight price observations, zero active offers.
- `scripts/run_live_dialogue_eval.py` checkpoints each completed case atomically and records per-case API calls, input/output tokens, retrieval mode counts, latency, and timeout errors. The current run is `C:\Users\amira\AppData\Local\Temp\opencode\live-dialogue-eval-final.json`; it is still running, so no 69-case completion or semantic quality score is claimed yet. A timeout is saved as an error and does not discard prior cases. The runner calculates case latency percentiles and leaves cost uncalculated because provider pricing is unverified. Hand scoring and old/new comparison remain follow-up acceptance work.
- No Telegram transport or real-client messaging was exercised. Current commercial catalog remains fail-closed: zero verified offers; no daily parser/scheduler.
- `git check-ignore .env anon.session data/edpalm.sqlite3` confirmed all three local sensitive paths are ignored. `git diff --check` passed (Git emitted line-ending conversion notices).
- The temporary allowlist-default change was reverted after it prevented testing the existing open-chat configuration. `Config()` and `.env.example` preserve the project's original default: `RESTRICT_TO_ALLOWED_CHATS=false`; the local `.env` has also been restored to this value. `HANDOFF_ENABLED=false` remains set locally. Telegram e2e was not run.

## MVP V2: RAG, structured state and fail-closed commercial layer (2026-11-29)

### Implemented

- Telegram runtime now initializes `RagV2` instead of the legacy playbook/catalog retriever. It reads only the 108 semantic chunks from `knowledge/edpalm_rag_v1/rag_chunks.jsonl`, with the frozen `text-embedding-3-large` C index (3072 dimensions, Top-K 8) and local FTS5 fallback. OP010 is excluded from normal retrieval. Index identity, route, source metadata, corpus/text hashes, dimensions and vector norms are checked before use; no index rebuild occurs at startup.
- External embeddings are enabled in the current local runtime using the separately configured embedding credential and sanitized queries; HTTP 200/3072-dimension vector retrieval was verified on synthetic content on 2026-11-29. Keep endpoint approval and customer-data handling under operator control.
- Ordinary turns receive one retrieved-evidence projection and compact per-chat/per-child structured state. Legacy sales-skill and consultation-guidance tools are removed from the V2 model tool list. Read-only RAG search remains available when the initial Top-K does not suffice. Python stages state updates, enforces message revision checks, manages transport, and validates handoff status.
- Commercial catalog loader and explicit operator update command are implemented with validation, backup/change history and atomic replacement. Current supplied data remains `research_snapshot_not_live_catalog`: eight diagnostic observations, zero active approved offers, price publication disabled. Thus current prices, discounts and payment schedules are not publishable. No daily scraper/scheduler is implemented.
- A source-audit test now treats absent legacy research archive files as omitted distribution artifacts, while still rejecting any absent file marked as a retrieval source. Vector integrity verification performs local manifest/source/vector checks without rebuilding the absent provider cache; its report explicitly marks provider-cache comparison unavailable.

### Verification completed locally

- `python -X utf8 -m pytest -q` — **336 passed in 17.63s**.
- `python -X utf8 -m pytest tests -q` from `EdPalm_RAG_Lab/EdPalm_RAG_Lab` — **87 passed in 15.17s** (two dependency deprecation/future warnings).
- `python -X utf8 edpalm_rag_v1/edpalm_rag_v1/validate_package.py` — passed; 109 chunks, 69 evaluation cases still not run, eight price observations and zero active offers.
- `python -X utf8 -m scripts.verify_index_integrity` from the lab root — verified 648 vectors and local index/source checks; provider-cache cross-check explicitly `not_available_in_distribution`. Calling the script by file path fails because `raglab` is not on `sys.path`; use module invocation from the lab root.
- `git diff --check` — passed (Git only reported line-ending conversion notices). `git check-ignore .env anon.session data/edpalm.sqlite3` confirmed all three are ignored. Focused commercial/RAG/runtime/handoff tests — **28 passed in 5.03s**.
- Historical note for the earlier offline integration pass: no external embedding, LLM, or Telegram request was made then. The later live synthetic embedding/LLM checks are listed at the top of this report.

### Acceptance status and limits

- No real Telegram messages or client data were sent. Telegram has not been restarted or live-smoke-tested. Configure a restricted allowlist containing only synthetic test accounts before any transport demo; the repository default can accept all private chats when the allowlist is empty.
- Current status is superseded by the Live verification update above: live vector retrieval and one synthetic GPT generation passed. The 69-case dialogue evaluation, same-model old/new comparison, semantic quality scoring, aggregate p50/p95, and confirmed cost comparison remain incomplete.
- Handoff notification and pause logic is covered by offline tests but not verified against a newly configured demo recipient. CRM integration, payment status, site tracking, follow-up scheduler and operator resume UI are not connected.
- The research lab distribution omits the legacy `edpalm_research/` archive. Its source manifest preserves these paths as archival records; missing entries are explicitly non-retrieval sources. The zero-byte embedding cache is not reconstructed.

Remaining acceptance tasks: run a restricted synthetic Telegram demo after the owner supplies and allowlists a test account; review and hand-score the 69-case live dialogue run; execute a same-model old/new comparison; confirm provider pricing before estimating costs; configure and verify a test handoff recipient. Embedding endpoint access and vector retrieval are now confirmed with synthetic requests. No real-client Telegram messages were sent.

## Ускорение ответов и смена модели (2026-11-27)

Замеры на реальном API показали, что задержка складывалась не из Telegram, а из лишних циклов модели: приветствие стоило 34,6 с и 10 328 входных токенов ради ответа в 12 токенов, а новый вопрос во время генерации ожидал завершения устаревшего запроса (77,3 с на ход).

Внесены изменения:

- `app/config.py` — `model` берётся из `LLM_MODEL`, добавлены `reasoning_effort`, `max_completion_tokens`, отбивка сокращена с 20 до 12 с.
- `app/llm/llm_client.py` — поддержка `reasoning_effort` с откатом при 400/404/422, лог имени модели, защита от обрыва: `finish_reason=length` не отдаёт клиенту обрезанный текст и не исполняет неполный tool call, вместо этого один повтор с увеличенным бюджетом.
- `app/agent/tools.py` — `TURN_TOOLS` без `get_customer_context` (контекст уже в промпте); `TOOLS` сохранён для совместимости.
- `app/agent/runtime.py` — каталог предзагружается нейтральным запросом, поэтому класс в первом сообщении даёт цены; из guidance убраны служебные поля; `final_after_tools` не финализирует прозу до результата read-tool.
- `app/agent/conversation.py` — новое сообщение отменяет устаревшую генерацию; `shutdown` отменяет только модель, не доставку.
- `prompts/system.md` — запрет «сейчас посмотрю/уточню детали», правило «один ход — одно действие», компактный формат ответа по тарифам, запрет переспрашивать уже названный класс.

Новые проверки: `tests/test_supersede_generation.py`, `tests/test_llm_truncation.py`, `scripts/live_latency_check.py`, `scripts/live_class_first_check.py`, `scripts/live_scenario_check.py`.

Фактические результаты: `.\.venv\Scripts\python.exe -m pytest -q` — **324 passed in 15.73s**. Синтетический диалог через настоящий API: p50 **6,8–7,9 с** на ход против 30–40 с до правок. Сценарии с классом в первом сообщении: 5 класс → 260/300/1100/3500 USD, 9 класс без ГИА → 360 USD, 11 класс → 1600/1900/3500 USD. Отказ и жалоба обрабатываются без дожима и без повторной оплаты.

Ограничения: провайдер даёт нестабильную задержку (один и тот же запрос — от 4,5 до 34 с), поэтому отдельные таймауты остаются возможными; это внешнее ограничение, а не гарантия скорости. Модель `LLM_MODEL` должна быть разрешена ключом, иначе API вернёт 403. Реальный Telegram-транспорт после этих изменений не запускался; live-проверка выполнена только синтетическими сообщениями.


## Реализация пакета изменений (2026-11-26)

Внесены изменения в `app/config.py`, `app/telegram/transport.py`, `app/agent/conversation.py`, новый `app/agent/formatting.py`, `app/storage/sqlite_store.py`, `app/agent/runtime.py`, `app/agent/tools.py` и `prompts/system.md`. Добавлены регрессионные тесты для нормализации медиа, разбиения/мультибаббл доставки, timeout recovery, фаз чтения/typing, handoff fallback, скоринга и защитного ответа. Обновлены тесты последовательности чтения, retry и совместимости handoff, а также README.

Проверка: ` .\.venv\Scripts\python.exe -m pytest -q ` — **251 passed in 14.90s**. Тесты используют fake-клиенты и `SQLiteStore(':memory:')` (тест миграции — отдельный временный `tmp_path`); транспортный entrypoint не запускался, реального Telegram/API не вызывали, рабочие `data/*.sqlite3` не открывали и не меняли. Секретные значения не выводились. `git diff --check` завершился без замечаний. Фактический `git diff --stat` по отслеживаемым файлам: 14 файлов, 313 вставок и 100 удалений; кроме того добавлены новый модуль `app/agent/formatting.py` и девять новых тестовых файлов (неотслеживаемые файлы не включаются обычным `git diff --stat`).

Известные пределы: фоновые повторы и отбивки покрыты синтетическими тестами, но не проверялись с живым LLM/Telegram; дедупликация read-ID внутрипроцессная и сбрасывается при перезапуске. Доставка Telegram остаётся best-effort с состоянием `uncertain`, не exactly-once. Полнота карточки handoff использует сохранённые контекстные поля и согласие на передачу как признаки готовности, не CRM-данные. Каталоги `SOURCE_MATERIALS/CONTEXT/` и `SOURCE_MATERIALS/consultation_scripts/` в этой рабочей копии отсутствуют; использованы доступные `HANDOFF_EDPALM.md`, `PERSONA_SPEC.md`, аудит требований и acceptance. Расписание/цены/регламенты не расширялись.

## Исправление retrieval P0: широкие запросы и дубли цен

`app/knowledge/retriever.py` распознаёт явный запрос общего списка тарифов/цен при переданном grade и не применяет в таком случае только лексический `query_terms`-фильтр. Ограничения по классу, названному семейству, услуге, ГИА, месяцу доступа и учебному году продолжают действовать. При retrieval временно объединяются только утверждённые записи снимка `https://www.edpalm-school.online/` с одинаковыми `grades`, `tariff_family`, `name`, `service_type`, `gia_variant`, `access_until_month`, `academic_year`, `currency`, `payment_period`, `source_url`, `retrieved_at` и `source_sha256`. Числовые цены берутся из `price` и `evidence[].observed_price`; если есть значения, используется максимум со статусом `temporary_duplicate_max`, числом источников и явной оговоркой. Если числовых наблюдений нет, цена остаётся `null`. Сам `knowledge/product_catalog.json` и его аудиторские evidence не переписываются.

Это специальное временное продуктовое указание для известных повторных карточек этого снимка до исправления сайта, а не общий способ разрешать противоречащие официальные условия. Изменены `app/knowledge/retriever.py`, `app/agent/runtime.py`, `tests/test_catalog_broad_price_queries.py`, `tests/test_school_catalog.py`, `tests/test_runtime_catalog_projection.py` и `docs/website-catalog.md`. Targeted: `.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_catalog_broad_price_queries.py tests/test_school_catalog.py tests/test_runtime_catalog_projection.py` — **104 passed in 3.38s**. Полный suite: `.\\.venv\\Scripts\\python.exe -m pytest -q` — **272 passed in 15.45s**. Сетевой smoke и транспорт не запускались.

Dialogue audit, 2026-11-26: see [the redacted incident report](dialogue-audit-2026-11-26.md). All 113 working-database turns across six chats and eight additional archived turns were reviewed; both SQLite integrity checks returned `ok`. Read-only Telegram history checks confirmed seven media-only stickers absent from the application ledger and the last unanswered Denis input. No bot behavior changed, no data reset or new LLM call occurred. Temporary Telegram session copies used for history inspection were removed. Proposed repairs and the reset remain pending the user's requested discussion. Analyst-b currently uses the same GPT family as the main session; a different-family assignment is needed before the two-analyst implementation workflow. Latest actual unchanged-code offline result for this audit: **217 passed in 18.59s**; this is not live-provider acceptance.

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


## Dynamic sales-skill follow-up

Generated topic skills combine sheets 20, 21, 24, 25, 28, 29, 32 and 33. The build asserts 27 source-backed titles, 405 detailed sections, 108 dialogue rows, 208 new-client branches (T03 intentionally has none in sheet 32) and 216 renewal branches. Topic joins use exact normalized titles and explicit alternate-title/worksheet-sequence mappings for the renewal source; both exports are checked against expected counts. `load_sales_skill` drops the opposite customer-type variants and removes its parallel dialogue text. Stage cards are sourced from sheets 22, 23, 27, 34 and 35; measured serialized sizes are 4,243 characters (`new_discovery`), 4,251 (`renewal_discovery`) and 3,392 (`support_guard`), below the 6,000-character limit. Cross-cutting records from sheets 05, 06, 23 and 34 are in `knowledge/skills/cross_cutting/index.json`. Skills do not provide current commercial terms; retrieve those from the approved catalog. `docs/client-qualification-spec.md` documents qualification and handoff.

Sheet 29 contains 8 case rows, not 17 separately keyed records. Those cases are retained with stable D-series identifiers and attached to topics only where source-reference IDs match; it would be inaccurate to claim 17 source cases. The reply filter covers the requested D01–D17 code range. QA follow-up full suite: `.venv\Scripts\python -m pytest -q` — **319 passed in 30.57s**. The build command `.venv\Scripts\python scripts/build_skills.py` completed with the counts above. `git diff --check` completed without whitespace errors (Git emitted only line-ending conversion warnings). No Telegram transport or real clients were run.
