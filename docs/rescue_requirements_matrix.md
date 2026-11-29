# Rescue Requirements Matrix (V2.1)

Статус: живой аудит, обновляется по ходу работ. Требование → источник → место реализации → дефект → изменение → проверка.

## P0 — поведение продавца

| Требование | Источник | Место | Дефект | Изменение | Проверка |
|---|---|---|---|---|---|
| Полная sales policy в system prompt | ТЗ §4; RAG-пакет system_prompt.md | prompts/system.md | 3534 симв., роль «ассистента», нет рекомендаций/возражений/next steps | Новый канонический промпт V2.1 (~5.5КБ) из 3 источников | Главный regression-диалог на живом API |
| stage/readiness/request_kind в state | ТЗ §5; dialogue_policy.json; dialogue_state.example.json | sqlite_store.py + tools.py | Только legacy cold/warm/hot | Добавлены поля + JSON-колонки objections/open_questions с миграцией | Юнит-тест миграции и валидации (пройден локально) |
| Retrieval-запрос из намерения+фактов | ТЗ §6 | runtime.py | Склейка history[-6:] любых ролей | `_retrieval_query`: факты+цель, анафоры через state | Локальный тест (пройден) |
| Метаданные чанков модели | ТЗ §6 | runtime.py | Только id/text/title/provenance | `_project_chunk`: scope, limits, stages, handoff, dynamic_fields | В live regression |
| Приветствие без retrieval | ТЗ §12 | runtime.py | 8 чанков на «Добрый вечер» | `_needs_retrieval` фильтр | Локальный тест (пройден) |

## P0 — коммерческий слой

| Требование | Источник | Место | Дефект | Изменение | Проверка |
|---|---|---|---|---|---|
| Рабочий versioned каталог, независимый от Lab | ТЗ §7 | app/commercial/catalog.py | Чтение lab-копии | Планируется: knowledge/commercial/catalog.json | — |
| Исправленный validate_claims (Decimal, %, $, тариф/валюта) | ТЗ §7.3 | catalog.py:149–166 | 4 воспроизводимых дефекта | Планируется: структурированные claims | Контрпримеры из ТЗ |
| Парсер реальных источников | ТЗ §7.1 | scripts/update_commercial_catalog.py | Ручной установщик | Планируется: fetch/parse/validate | — |

## P0 — RAG-интеграция

| Требование | Источник | Место | Дефект | Изменение | Проверка |
|---|---|---|---|---|---|
| Асинхронный embedding | ТЗ §6 | rag_v2.py | Синхронный requests.post в async | Планируется | — |
| Число чанков из manifest | ТЗ §6 | rag_v2.py:66 | Hard-coded 109/108 | Планируется | — |
| Кэширование векторной матрицы | ТЗ §6 | rag_v2.py | Полная проверка на каждый запрос | Планируется | — |

## Сохранено без изменений

- Транспорт Telethon, debounce/revision/delivery — стабильные компоненты
- RAG-индексы (large__C, fts) — побайтно совпадают с Lab-оригиналами
- Handoff-механика с idempotency
