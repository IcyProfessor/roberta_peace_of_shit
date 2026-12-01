import asyncio
import logging

from app.agent.conversation import ConversationManager
from app.agent.runtime import AgentResult
from app.config import Config
from app.storage.sqlite_store import SQLiteStore


def _config(**overrides):
    values = dict(
        debounce_seconds=0,
        max_buffer_seconds=0,
        generation_timeout_seconds=0.05,
        max_generation_attempts=2,
        background_retry_attempts=0,
        slow_notice_seconds=10,
        typing_per_chunk_max_seconds=0,
    )
    values.update(overrides)
    return Config(**values)


async def _finish(manager):
    await asyncio.wait_for(asyncio.gather(*manager.tasks.values()), 2)


def test_preparation_cache_is_passed_only_to_explicit_runtime_capability():
    class CachedRuntime:
        supports_preparation_cache = True

        def __init__(self):
            self.caches = []

        async def generate(self, chat_id, batch, revision, current, *, preparation_cache=None):
            self.caches.append(preparation_cache)
            preparation_cache.setdefault('prepared', 0)
            preparation_cache['prepared'] += 1
            return AgentResult('reply')

        async def commit(self, chat_id, batch, revision, result, current):
            return result.content

    class LegacyRuntime:
        supports_preparation_cache = False

        def __init__(self):
            self.calls = 0

        async def generate(self, chat_id, batch, revision, current):
            self.calls += 1
            return AgentResult('reply')

        async def commit(self, chat_id, batch, revision, result, current):
            return result.content

    async def run():
        for runtime in (CachedRuntime(), LegacyRuntime()):
            store = SQLiteStore(':memory:')
            sent = []

            async def send(chat_id, text):
                sent.append(text)

            manager = ConversationManager(store, runtime, send, _config())
            await manager.enqueue(1, 1, 'question')
            await _finish(manager)
            if isinstance(runtime, CachedRuntime):
                assert len(runtime.caches) == 1
                assert runtime.caches[0]['prepared'] == 1
            else:
                assert runtime.calls == 1
            await manager.shutdown()
            store.close()

    asyncio.run(run())


def test_timeout_retry_reuses_preparation_cache_and_logs_attempts(caplog):
    class Runtime:
        supports_preparation_cache = True

        def __init__(self):
            self.calls = 0
            self.caches = []

        async def generate(self, chat_id, batch, revision, current, *, preparation_cache=None):
            self.calls += 1
            self.caches.append(preparation_cache)
            if self.calls == 1:
                # Raise the same classified failure as the timeout wrapper;
                # the existing timeout integration tests cover cancellation
                # of an actually running coroutine.
                raise asyncio.TimeoutError
            preparation_cache['retrieval'] = 'reused'
            return AgentResult('reply')

        async def commit(self, chat_id, batch, revision, result, current):
            return result.content

    async def run():
        runtime = Runtime()
        store = SQLiteStore(':memory:')
        sent = []

        async def send(chat_id, text):
            sent.append(text)

        manager = ConversationManager(store, runtime, send, _config(generation_timeout_seconds=.1))

        async def no_wait(chat_id, revision, current, seconds):
            return current()

        manager._retry_pause = no_wait
        await manager.enqueue(1, 1, 'question')
        await _finish(manager)
        assert runtime.calls == 2
        assert runtime.caches[0] is runtime.caches[1]
        assert runtime.caches[1]['retrieval'] == 'reused'
        assert sent == ['reply']
        await manager.shutdown()
        store.close()

    with caplog.at_level(logging.INFO, logger='app.agent.conversation'):
        asyncio.run(run())
    message = '\n'.join(record.getMessage() for record in caplog.records)
    assert 'attempts=2' in message
    assert 'timeout_retries=1' in message
    assert 'preparation_cache=True' in message


def test_slow_generation_skips_artificial_bubble_delay(caplog):
    class Runtime:
        supports_preparation_cache = False

        async def generate(self, chat_id, batch, revision, current):
            await asyncio.sleep(.01)
            return AgentResult('reply')

        async def commit(self, chat_id, batch, revision, result, current):
            return result.content

    async def run():
        store = SQLiteStore(':memory:')
        sent = []

        async def send(chat_id, text):
            sent.append(text)

        manager = ConversationManager(
            store, Runtime(), send,
            _config(slow_notice_seconds=.001, typing_per_chunk_max_seconds=.2),
        )
        await manager.enqueue(1, 1, 'question')
        await _finish(manager)
        assert 'reply' in sent
        await manager.shutdown()
        store.close()

    with caplog.at_level(logging.INFO, logger='app.agent.conversation'):
        asyncio.run(run())
    message = '\n'.join(record.getMessage() for record in caplog.records)
    assert 'delay_skipped_after_slow_generation=True' in message
    assert 'artificial_typing_delay_seconds=0.000' in message
