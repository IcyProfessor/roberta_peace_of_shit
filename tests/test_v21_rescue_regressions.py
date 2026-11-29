# -*- coding: utf-8 -*-
"""Regression test suite for V2.1 sales rescue (TZ §§4–11 & audit P0 items)."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.agent.runtime import AgentRuntime, _commercial_scope, _handoff_consent_evidence, _needs_retrieval
from app.commercial.catalog import load_catalog, select_offers, validate_claims
from app.config import Config
from app.llm.llm_client import LLMResponse
from app.storage.sqlite_store import SQLiteStore


def test_objections_merge_preserves_unresolved_across_turns(tmp_path):
    db_path = tmp_path / "state.sqlite3"
    store = SQLiteStore(str(db_path))
    store.update_context(1, objections=[
        {"text": "Слишком дорого", "status": "open"},
        {"text": "Сомнения в качестве обучения", "status": "open"},
    ])
    # Next turn model sends only the new objection about self-study
    store.update_context(1, objections=[
        {"text": "Ребёнок не будет заниматься самостоятельно", "status": "open"},
    ])
    objs = store.context(1)["objections"]
    texts = [o["text"] for o in objs]
    assert len(objs) == 3
    assert "Слишком дорого" in texts
    assert "Сомнения в качестве обучения" in texts
    assert "Ребёнок не будет заниматься самостоятельно" in texts

    # Explicit closing updates status without losing others; survives restart
    store.update_context(1, objections=[{"text": "Слишком дорого", "status": "answered"}])
    store.close()

    restarted = SQLiteStore(str(db_path))
    by_text = {o["text"]: o["status"] for o in restarted.context(1)["objections"]}
    restarted.close()
    assert by_text["Слишком дорого"] == "answered"
    assert by_text["Сомнения в качестве обучения"] == "open"
    assert by_text["Ребёнок не будет заниматься самостоятельно"] == "open"


def test_open_questions_merge_and_explicit_resolution():
    store = SQLiteStore(":memory:")
    store.update_context(1, open_questions=["Страна проживания", "Подтверждённый последний класс"])
    store.update_context(1, open_questions=["Приемлемый бюджет"], resolved_open_questions=["Страна проживания"], next_step=None)
    qs = store.context(1)["open_questions"]
    store.close()
    assert "Страна проживания" not in qs
    assert "Подтверждённый последний класс" in qs
    assert "Приемлемый бюджет" in qs


@pytest.mark.parametrize("text,selected,expected", [
    ("Стоимость 50 тысяч рублей", [], False),
    ("Скидка 40%", [], True),
    ("Рассрочка 0%", [], True),
    ("Стоимость 50 000 ₽", [{"price": {"amount": 50000.0, "currency": "RUB"}}], True),
    ("Цена $500", [{"price": {"amount": 500, "currency": "USD"}}], True),
    ("Цена $5", [{"price": {"amount": 500, "currency": "USD"}}], False),
    ("Стоимость 49 999 ₽", [{"price": {"amount": 50000, "currency": "RUB"}}], False),
    ("8 класс, 7 дней гостевой доступ", [{"price": {"amount": 50000, "currency": "RUB"}}], True),
    ("Это 4166 ₽ в месяц", [{"price": {"amount": 50000, "currency": "RUB"}}], False),
    ("Цена $500", [{"price": {"amount": 500, "currency": "RUB"}}], False),
    ("Цена 50 000 ₽ на Базовый", [{"name": "Классный", "price": {"amount": 50000, "currency": "RUB"}}], False),
    ("Цена 50 000 ₽ на Классный", [{"name": "Классный", "price": {"amount": 50000, "currency": "RUB"}}], True),
])
def test_validate_claims_counterexamples(text, selected, expected):
    assert validate_claims(text, selected) is expected


@pytest.mark.parametrize("greeting", [
    "Добрый вечер",
    "Доброе утро!",
    "Доброго утра!",
    "Доброго дня",
    "Доброго вечера!",
    "Здравствуйте",
    "Привет!",
    "Спасибо большое!",
])
def test_greeting_variants_skip_retrieval(greeting):
    assert _needs_retrieval(greeting, []) is False


def test_short_substantive_question_triggers_retrieval():
    assert _needs_retrieval("А сколько?", [{"role": "user", "content": "Расскажите про Классный"}]) is True


def test_handoff_consent_evidence_distinguishes_intent_and_consent():
    assert _handoff_consent_evidence("Подключите живого менеджера", []) is True
    assert _handoff_consent_evidence("Давайте оформлять, что делать?", []) is True
    assert _handoff_consent_evidence("да", [{"role": "assistant", "content": "Могу передать ваш запрос консультанту. Передать?"}]) is True
    assert _handoff_consent_evidence("да", [{"role": "assistant", "content": "Про документы расскажу отдельно."}]) is False
    assert _handoff_consent_evidence("Сколько стоит 8 класс?", []) is False


async def test_submit_turn_single_call_saves_recommendation_urgency_and_hot_handoff():
    store = SQLiteStore(":memory:")
    cards = []

    async def notify(chat_id, card):
        cards.append((chat_id, card))
        return "notified"

    class OneCallLLM:
        def __init__(self):
            self.calls = 0

        async def complete_agent_step(self, messages, tools=None):
            self.calls += 1
            return LLMResponse(
                content="",
                tool_calls=[{
                    "id": "call_1",
                    "name": "submit_turn",
                    "arguments": {
                        "reply": "Предлагаю тариф «Классный» и передаю заявку специалисту.",
                        "state_patch": {
                            "stage": "handoff",
                            "request_kind": "sales",
                            "readiness": "ready_to_buy",
                            "lead_temperature": "warm",  # runtime must reconcile ready_to_buy -> hot
                            "children_updates": [{"label": "сын", "target_grade": 8}],
                            "objections": [{"text": "боится самостоятельности", "status": "open"}],
                        },
                        "recommendation": {
                            "child_label": "сын",
                            "primary_tariff": "Классный",
                            "alternative_tariff": "Базовый",
                            "reason": "нужен наставник и расписание",
                        },
                        "handoff_proposal": {
                            "requested": True,
                            "reason": "Готовность к оформлению 8 класса",
                            "summary": "Сын, 8 класс, выбран Классный.",
                            "client_consent": True,
                        },
                    },
                }],
            )

    llm = OneCallLLM()
    cfg = Config(handoff_enabled=True, handoff_chat_id=555000111, handoff_username=None)
    runtime = AgentRuntime(store, llm, None, config=cfg, notifier=notify)
    batch = [{"message_id": 10, "raw_text": "В 8 класс прямо сейчас, давайте оформлять!"}]
    res = await runtime.generate(701, batch, 1, lambda: True)
    reply = await runtime.commit(701, batch, 1, res, lambda: True)

    ctx = store.context(701)
    store.close()
    assert llm.calls == 1
    assert ctx["lead_temperature"] == "hot"
    assert ctx["lead_urgency"] == "high"
    assert ctx["recommendation"]["primary_tariff"] == "Классный"
    assert ctx["handoff_consent"] is True
    assert len(cards) == 1
    assert "Срочность: high" in cards[0][1]
    assert "Классный" in cards[0][1]
    assert "Передала ваш запрос менеджеру" in reply


def test_commercial_catalog_hot_reload_and_fixture_selection(tmp_path):
    base = load_catalog()
    cat_file = tmp_path / "catalog.json"
    cat_file.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")

    store = SQLiteStore(":memory:")
    runtime = AgentRuntime(store, None, None, catalog_path=cat_file)
    assert runtime.commercial_catalog["offers"] == []

    # Replace on disk with test fixture catalog and trigger hot reload
    fixture_data = json.loads((Path("knowledge/commercial/test_fixture_catalog.json")).read_text(encoding="utf-8"))
    cat_file.write_text(json.dumps(fixture_data, ensure_ascii=False), encoding="utf-8")
    runtime._reload_commercial_catalog()
    assert len(runtime.commercial_catalog["offers"]) == 4
    store.close()
