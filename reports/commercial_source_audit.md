# Public commercial source refresh

Дата снимка: `2026-12-01T15:33:18Z`. Сбор выполнен штатными публичными HTTP-запросами без обхода авторизации и без отправки форм.

## 1. Статус проверенных публичных страниц

| Source ID | URL | Рынок | HTTP | Размер (байт) | SHA-256 (префикс) | Структурных карточек | Наблюдения сумм |
|---|---|---|---:|---:|---|---:|---|
| `PW_EDPALM_MAIN` | https://www.edpalm-school.online/ | INTL | 200 | 15959584 | `15a9fb97754f` | 85 | $: 110, 120, 150, 160, 180 |
| `PW_HSS_MAIN` | https://hss.center/ | RU | 200 | 403513 | `7d1efe20dc3f` | 51 | RUB: 4500; $: 98 |
| `PW_HSS_GRADUATES` | https://hss.center/graduates | RU | 200 | 245780 | `0ff6330c4f21` | 51 | RUB: 125000, 150000, 250000, 27000; $: 10, 11 |
| `PW_HSS_PERSONAL` | https://hss.center/personal | RU | 200 | 201049 | `40ebe8fef8c4` | 0 | RUB: 250000; $: 10, 11 |
| `PW_HSS_DIGITAL` | https://hss.center/digital-school | RU | 200 | 349797 | `548ad56a7219` | 51 | $: 10, 11 |
| `PW_HSS_ATTESTATION` | https://hss.center/online-attestation | RU | 200 | 269855 | `86aad025a633` | 51 | $: 10, 11, 39 |
| `PW_HSS_CORRESPONDENCE` | https://hss.center/correspondence | RU | 200 | 218746 | `0874bab7ee0d` | 51 | $: 10, 11 |

International cards: 85; Russian price observations: 255; terms evidence: 63; active offers: 0.

Russian grade prices are present in public Next Flight JSON (byClass / flatPrice / giaPrice).
No JavaScript execution, login, form, checkout or purchase is used.
All parsed prices and terms remain observation_only / quote_eligible=false until year, currency, tariff scope and contract eligibility are reviewed.
Expired CMS promotions (e.g. WHITEFRIDAY, BIGSALE) retain their original end dates and are never treated as current discounts.

Errors: none

Examples (diagnostic only):
- RU grade 1 Базовый: 12500 RUB; next_f:55:$[3]["pricing"]["bazovy"].byClass
- RU grade 2 Базовый: 16500 RUB; next_f:55:$[3]["pricing"]["bazovy"].byClass
- INTL grade 1 Тариф «Базовый»: 150 $ (ISO unknown); #comp-mrp96na81__item1
- INTL grade 1 Тариф «Базовый»: 200 $ (ISO unknown); #comp-mrp96na81__item1
