import asyncio
import logging
import time
import random
from contextlib import asynccontextmanager
from app.config import Config
from app.agent.formatting import split_into_bubbles
from app.storage.sqlite_store import now as utc_now

log=logging.getLogger(__name__)

class _Superseded(Exception):
    """A newer input revision cancelled model generation, not the chat worker."""


@asynccontextmanager
async def no_typing(chat_id): yield

class ConversationManager:
    def __init__(self, store, runtime, send_message, config=None, typing_action=None, read_acknowledge=None):
        self.store,self.runtime,self.send_message=store,runtime,send_message
        self.config=config or Config(); self.typing_action=typing_action or no_typing
        self.read_acknowledge=read_acknowledge
        self.generations = {}
        self.tasks={}; self.versions={}; self.first={}; self.last={}; self.typing_until={}; self.last_read={}; self.read_tasks={}; self.notice_sent_revisions=set(); self.closed=False

    def allowed(self, chat_id, is_private=True, out=False, text='x'):
        return bool(is_private and not out and text and text.strip() and chat_id not in self.config.blocked_chat_ids and (not (self.config.allowed_chat_ids or self.config.restrict_to_allowed_chats) or chat_id in self.config.allowed_chat_ids))

    async def enqueue(self, chat_id, message_id, text, is_private=True, out=False):
        if self.closed or not self.allowed(chat_id,is_private,out,text): return False
        if not self.store.add_incoming(chat_id,message_id,text): return False
        now=time.monotonic(); previous=self.last.get(chat_id); active=previous is not None and now-previous <= self.config.active_chat_window_seconds
        self.versions[chat_id]=self.versions.get(chat_id,0)+1
        generation = self.generations.get(chat_id)
        if generation is not None and not generation.done():
            generation.cancel()
        self.last[chat_id]=now; self.first.setdefault(chat_id,now)
        # Acknowledge each incoming ID immediately; failures never block buffering.
        read_ids=self.last_read.setdefault(chat_id,set())
        if message_id not in read_ids and self.read_acknowledge is not None:
            read_ids.add(message_id)
            async def acknowledge():
                await asyncio.sleep(self.config.active_read_delay_seconds if active else self.config.first_read_delay_seconds)
                try: await self.read_acknowledge(chat_id,[{'message_id':message_id}])
                except Exception as exc: log.warning('read acknowledgement failed chat=%s exception=%s',chat_id,type(exc).__name__)
            self.read_tasks.setdefault(chat_id,[]).append(asyncio.create_task(acknowledge()))
        self._start(chat_id)
        return True

    async def handle_event(self,event,text=None):
        return await self.enqueue(event.chat_id,event.id,event.raw_text if text is None else text,is_private=event.is_private,out=bool(getattr(event,'out',False)))

    def _start(self,chat_id):
        if not self.allowed(chat_id): return
        if not self.closed and not self.store.state(chat_id)['bot_paused'] and (chat_id not in self.tasks or self.tasks[chat_id].done()):
            self.tasks[chat_id]=asyncio.create_task(self._worker(chat_id))

    def recover(self):
        for chat_id in self.store.pending_chats():
            if not self.allowed(chat_id): continue
            self.first[chat_id]=self.last[chat_id]=time.monotonic(); self._start(chat_id)

    def notify_typing(self,chat_id): self.typing_until[chat_id]=time.monotonic()+self.config.typing_ttl_seconds

    def resume_chat(self,chat_id):
        self.store.pause(chat_id,False); self.first[chat_id]=self.last[chat_id]=time.monotonic(); self._start(chat_id)

    async def _wait(self,chat_id):
        while True:
            now=time.monotonic()
            deadline=min(self.first.get(chat_id,now)+self.config.max_buffer_seconds,max(self.last.get(chat_id,now)+self.config.debounce_seconds,self.typing_until.get(chat_id,0)))
            if deadline<=now: return
            await asyncio.sleep(min(deadline-now,0.05))

    async def _worker(self,chat_id):
        immediate=False
        try:
            while not self.closed and not self.store.state(chat_id)['bot_paused']:
                if not self.store.buffered(chat_id): break
                if not immediate: await self._wait(chat_id)
                await self._drain_reads(chat_id)
                batch=self.store.buffered(chat_id); revision=self.versions.get(chat_id,0)
                current=lambda: not self.closed and not self.store.state(chat_id)['bot_paused'] and self.versions.get(chat_id,0)==revision
                started=time.monotonic()
                result=await self._generate_recovering(chat_id,batch,revision,current)
                if result is None:
                    if not current() and not self.closed and not self.store.state(chat_id)['bot_paused']:
                        immediate=True
                        continue
                    break
                log.info('generation completed chat=%s revision=%s elapsed_seconds=%.3f',chat_id,revision,time.monotonic()-started)
                if not current() or result.stale:
                    immediate=True; continue
                # commit may notify the manager and export a transcript BEFORE
                # the customer send below. Its confirmed_handoff_ack is only a
                # planned reply: _deliver_transcript must omit it from delivered
                # history or explicitly label it as planned until send succeeds.
                answer=await self.runtime.commit(chat_id,batch,revision,result,current)
                # A confirmed external action remains factual when newer input
                # arrives during notification. Only its runtime-authored receipt
                # may cross the revision boundary, never generated prose.
                confirmed_ack=getattr(result,'confirmed_handoff_ack',None)
                if self.closed: break
                if confirmed_ack is not None:
                    answer=confirmed_ack
                elif not current() or answer is None:
                    immediate=True; continue
                if self.store.state(chat_id)['bot_paused'] and not result.handoffs: break
                handoff=bool(result.handoffs)
                bubbles=[answer] if handoff or getattr(result,'confirmed_handoff_ack',None) else split_into_bubbles(answer,self.config.max_bubbles)
                turn=self.store.begin_delivery(chat_id,revision,batch,answer,bubbles)
                delivered=0; interrupted=False; failed=False
                for index,bubble in enumerate(bubbles):
                    if index>0 and not current(): interrupted=True; break
                    try:
                        delay=min(len(bubble)/60.0,self.config.typing_per_chunk_max_seconds)
                        try: typing_context=self.typing_action(chat_id,max_seconds=self.config.typing_per_chunk_max_seconds)
                        except TypeError: typing_context=self.typing_action(chat_id)
                        async with typing_context:
                            if delay>0: await asyncio.sleep(delay)
                            await self.send_message(chat_id,bubble)
                        delivered+=1
                    except asyncio.CancelledError:
                        self.store.complete_delivery(turn,chat_id,revision,batch,'uncertain',delivered); raise
                    except Exception as exc:
                        failed=True
                        log.error('send failed chat=%s exception=%s',chat_id,type(exc).__name__)
                        break
                if not failed and not interrupted and delivered==len(bubbles):
                    self.store.complete_delivery(turn,chat_id,revision,batch,'sent',delivered)
                elif interrupted and delivered:
                    # Commit the actually delivered prefix as the completed turn;
                    # new input remains buffered and will be handled next.
                    self.store.complete_delivery(turn,chat_id,revision,batch,'sent',delivered)
                else:
                    self.store.complete_delivery(turn,chat_id,revision,batch,'uncertain',delivered)
                    if interrupted: immediate=True
                immediate=True; self.first[chat_id]=self.last.get(chat_id,time.monotonic())
        except asyncio.CancelledError: raise
        except Exception as exc: log.error('worker stopped; buffer preserved chat=%s exception=%s',chat_id,type(exc).__name__)
        finally: self.first.pop(chat_id,None)

    async def _generate_recovering(self,chat_id,batch,revision,current):
        attempts=max(1,self.config.max_generation_attempts)
        backoffs=(2,6,15)
        for attempt in range(attempts):
            if not current() or self.store.state(chat_id)['bot_paused']: return None
            try:
                return await self._generate_timed(chat_id,batch,revision,current)
            except _Superseded:
                # Newer input arrived: drop this answer instead of waiting for it.
                return None
            except asyncio.TimeoutError:
                log.warning('generation timed out chat=%s revision=%s attempt=%s',chat_id,revision,attempt+1)
                if not current() or self.store.state(chat_id)['bot_paused']: return None
                if attempt+1<attempts and not await self._retry_pause(chat_id,revision,current,backoffs[min(attempt,len(backoffs)-1)]): return None
        for attempt in range(max(0,self.config.background_retry_attempts)):
            if self.closed or self.store.state(chat_id)['bot_paused'] or not current(): return None
            if not await self._retry_pause(chat_id,revision,current,self.config.background_retry_seconds): return None
            try: return await self._generate_timed(chat_id,batch,revision,current)
            except _Superseded: return None
            except asyncio.TimeoutError: log.warning('background generation timed out chat=%s attempt=%s',chat_id,attempt+1)
        if current() and not self.closed and not self.store.state(chat_id)['bot_paused']:
            failures=('Сейчас не удалось закончить проверку, но Ваш вопрос сохранён. Я продолжу, когда появится возможность.',
                      'Проверка пока не завершилась. Ваш вопрос сохранён, и его не нужно отправлять повторно.',
                      'Не получилось проверить информацию сейчас. Вопрос остаётся сохранённым — вернусь к нему при следующем сообщении.')
            try: await self.send_message(chat_id,random.choice(failures))
            except Exception as exc: log.warning('final failure notice failed chat=%s exception=%s',chat_id,type(exc).__name__)
        return None

    async def _retry_pause(self,chat_id,revision,current,seconds):
        deadline=time.monotonic()+seconds
        while current() and not self.closed and not self.store.state(chat_id)['bot_paused']:
            remaining=deadline-time.monotonic()
            if remaining<=0: return True
            await asyncio.sleep(min(.05,remaining))
        return False

    async def _drain_reads(self,chat_id):
        while self.read_tasks.get(chat_id):
            pending=self.read_tasks.pop(chat_id)
            await asyncio.gather(*pending,return_exceptions=True)

    async def _generate_timed(self,chat_id,batch,revision,current):
        task=asyncio.create_task(self.runtime.generate(chat_id,batch,revision,current))
        self.generations[chat_id]=task
        notice=asyncio.create_task(self._slow_notice(chat_id,revision,current))
        try:
            return await asyncio.wait_for(task,timeout=self.config.generation_timeout_seconds)
        except asyncio.CancelledError:
            # A cancelled inner task means newer input arrived; a cancelled worker
            # means shutdown. Only the first case may continue the loop.
            worker=asyncio.current_task()
            if worker is not None and worker.cancelling(): raise
            raise _Superseded()
        finally:
            notice.cancel(); await asyncio.gather(notice,return_exceptions=True)
            if self.generations.get(chat_id) is task: self.generations.pop(chat_id,None)

    async def _slow_notice(self,chat_id,revision,current):
        await asyncio.sleep(self.config.slow_notice_seconds)
        if not current(): return
        token=(chat_id,revision)
        if token in self.notice_sent_revisions: return
        state=self.store.state(chat_id); stamp=time.time()
        last=state.get('hold_notice_at')
        if last is not None and stamp-float(last)<self.config.hold_notice_cooldown_seconds: return
        self.notice_sent_revisions.add(token)
        self.store.db.execute('UPDATE chat_state SET hold_notice_at=?,updated_at=? WHERE chat_id=?',(stamp,utc_now(),chat_id)); self.store.db.commit()
        notices=('Секунду, уточняю детали — скоро вернусь с ответом.','Немного времени, проверяю информацию для Вас.','Сейчас уточню детали и отвечу.');
        try: await self.send_message(chat_id,random.choice(notices))
        except Exception as exc: log.warning('slow notice failed chat=%s exception=%s',chat_id,type(exc).__name__)

    async def shutdown(self):
        self.closed=True
        for task in list(self.generations.values()): task.cancel()
        for task in self.tasks.values(): task.cancel()
        await asyncio.gather(*self.tasks.values(),return_exceptions=True)
        pending=[task for tasks in self.read_tasks.values() for task in tasks if not task.done()]
        for task in pending: task.cancel()
        await asyncio.gather(*pending,return_exceptions=True)
