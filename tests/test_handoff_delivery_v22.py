import asyncio
from pathlib import Path

from app.agent.runtime import AgentResult, AgentRuntime
from app.config import Config
from app.storage.sqlite_store import SQLiteStore
from app.telegram.transport import TelegramTransport


def _runtime(store, notify, file_sender=None, tmp_path=None):
    runtime = AgentRuntime(
        store,
        None,
        None,
        Config(handoff_enabled=True, handoff_chat_id=77),
        notify,
        file_sender=file_sender,
    )
    if tmp_path is not None:
        runtime._transcript_dir = Path(tmp_path)
    return runtime


def _result(**proposal):
    return AgentResult(
        'Продолжим здесь.',
        handoffs=[{
            'reason': 'проверка условий',
            'summary': 'Ситуация без секретов.',
            'client_consent': True,
            **proposal,
        }],
    )


def test_refusal_never_creates_handoff_or_ack():
    async def run():
        store = SQLiteStore(':memory:')
        notify_calls = []

        async def notify(*args):
            notify_calls.append(args)
            return 'notified'

        runtime = _runtime(store, notify)
        result = AgentResult(
            'Я не буду передавать запрос специалисту, продолжу здесь.',
            handoff_proposal={'requested': True, 'client_consent': False},
        )
        result.updates.append({'handoff_consent': False})
        answer = await runtime.commit(1, [{'message_id': 10, 'raw_text': 'Не передавайте'}], 1, result, lambda: True)
        assert not notify_calls
        assert not store.rows('SELECT * FROM handoffs')
        assert result.confirmed_handoff_ack is None
        assert 'передавать' in answer

    asyncio.run(run())


def test_batch_message_ids_are_the_idempotency_key_and_file_retry_is_only_file(tmp_path):
    async def run():
        store = SQLiteStore(':memory:')
        card_calls = []
        file_calls = []
        file_attempts = 0

        async def notify(*args):
            card_calls.append(args)
            return 'notified'

        async def send_file(*args, **kwargs):
            nonlocal file_attempts
            file_attempts += 1
            file_calls.append((args, kwargs))
            return 'failed' if file_attempts == 1 else 'sent'

        runtime = _runtime(store, notify, send_file, tmp_path)
        store.update_context(1, handoff_consent=True)
        batch = [
            {'message_id': 10, 'raw_text': 'Передайте запрос.'},
            {'message_id': 11, 'raw_text': 'И приложите историю.'},
        ]
        first = await runtime.commit(1, batch, 1, _result(), lambda: True)
        second = await runtime.commit(1, batch, 1, _result(reason='изменённая формулировка'), lambda: True)
        assert len(card_calls) == 1
        assert len(file_calls) == 2
        assert card_calls[0][0] == 77
        assert first == second
        row = store.rows('SELECT status,card_status,file_status,source_message_ids FROM handoffs')[0]
        assert row['status'] == 'notified'
        assert row['card_status'] == 'notified'
        assert row['file_status'] == 'sent'
        assert row['source_message_ids'] == '[10, 11]'

    asyncio.run(run())


def test_transcript_excludes_pending_draft_and_redacts_sensitive_batch(tmp_path):
    async def run():
        store = SQLiteStore(':memory:')
        store.add_incoming(1, 20, 'код 123456')
        store.begin_delivery(1, 1, [{'message_id': 20, 'raw_text': 'draft'}], 'UNSENT DRAFT')
        sent = store.begin_delivery(1, 2, [{'message_id': 19, 'raw_text': 'старый'}], 'готовый ответ')
        store.complete_delivery(sent, 1, 2, [{'message_id': 19, 'raw_text': 'старый'}], 'sent', 1)
        paths = []

        async def notify(*args):
            return 'notified'

        async def send_file(chat_id, path, **kwargs):
            paths.append(path)
            return 'sent'

        runtime = _runtime(store, notify, send_file, tmp_path)
        store.update_context(1, handoff_consent=True)
        await runtime.commit(
            1,
            [{'message_id': 20, 'raw_text': 'код 123456 и номер карты 4111 1111 1111 1111'}],
            3,
            _result(),
            lambda: True,
        )
        text = Path(paths[0]).read_text(encoding='utf-8')
        assert 'UNSENT DRAFT' not in text
        assert '123456' not in text
        assert '4111' not in text
        assert 'код [скрыто]' in text

    asyncio.run(run())


def test_transport_send_file_is_awaited_and_has_explicit_status():
    async def run():
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        transport = TelegramTransport(Config(handoff_enabled=True, handoff_chat_id=77))
        transport._manager_config_key = (77, None)
        transport._verified_manager_peer = 'verified-peer'
        transport.client = SimpleNamespace(send_file=AsyncMock())
        status = await transport.send_file(77, 'synthetic-transcript.md')
        assert status == 'sent'
        transport.client.send_file.assert_awaited_once_with(
            'verified-peer',
            'synthetic-transcript.md',
            caption='История обращения EdPalm',
            force_document=True,
        )

    asyncio.run(run())
