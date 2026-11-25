import asyncio
import logging
import time
from contextlib import asynccontextmanager
from app.config import Config

log=logging.getLogger(__name__)

@asynccontextmanager
async def no_typing(chat_id): yield

class ConversationManager:
    def __init__(self, store, runtime, send_message, config=None, typing_action=None, before_generation=None):
        self.store,self.runtime,self.send_message=store,runtime,send_message
        self.config=config or Config(); self.typing_action=typing_action or no_typing
        self.before_generation=before_generation
        self.tasks={}; self.versions={}; self.first={}; self.last={}; self.typing_until={}; self.closed=False

    def allowed(self, chat_id, is_private=True, out=False, text='x'):
        return bool(is_private and not out and text and text.strip() and chat_id not in self.config.blocked_chat_ids and (not (self.config.allowed_chat_ids or self.config.restrict_to_allowed_chats) or chat_id in self.config.allowed_chat_ids))

    async def enqueue(self, chat_id, message_id, text, is_private=True, out=False):
        if self.closed or not self.allowed(chat_id,is_private,out,text): return False
        if not self.store.add_incoming(chat_id,message_id,text): return False
        self.versions[chat_id]=self.versions.get(chat_id,0)+1
        self.last[chat_id]=time.monotonic(); self.first.setdefault(chat_id,self.last[chat_id]); self._start(chat_id)
        return True

    async def handle_event(self,event):
        return await self.enqueue(event.chat_id,event.id,event.raw_text,is_private=event.is_private,out=bool(getattr(event,'out',False)))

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
        timeout_continued=False
        try:
            while not self.closed and not self.store.state(chat_id)['bot_paused']:
                if not self.store.buffered(chat_id): break
                if not immediate: await self._wait(chat_id)
                batch=self.store.buffered(chat_id); revision=self.versions.get(chat_id,0)
                current=lambda: not self.closed and self.versions.get(chat_id,0)==revision
                if self.before_generation is not None:
                    try:
                        await self.before_generation(chat_id,batch)
                    except Exception as exc:
                        log.warning('pre-generation hook failed chat=%s exception=%s',chat_id,type(exc).__name__)
                    if not current():
                        immediate=False
                        continue
                async with self.typing_action(chat_id):
                    started=time.monotonic()
                    log.info('generation started chat=%s revision=%s batch_size=%s',chat_id,revision,len(batch))
                    try:
                        result=await asyncio.wait_for(self.runtime.generate(chat_id,batch,revision,current),timeout=self.config.generation_timeout_seconds)
                    except asyncio.TimeoutError:
                        log.warning('generation timed out chat=%s revision=%s elapsed_seconds=%.3f pending_messages=%s',chat_id,revision,time.monotonic()-started,len(self.store.buffered(chat_id)))
                        if (not timeout_continued and not current() and not self.closed
                                and not self.store.state(chat_id)['bot_paused']):
                            timeout_continued=True
                            immediate=True
                            continue
                        break
                    log.info('generation completed chat=%s revision=%s elapsed_seconds=%.3f',chat_id,revision,time.monotonic()-started)
                    if not current() or result.stale:
                        immediate=True; continue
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
                    turn=self.store.begin_delivery(chat_id,revision,batch,answer)
                    try: await self.send_message(chat_id,answer)
                    except asyncio.CancelledError:
                        self.store.complete_delivery(turn,chat_id,revision,batch,'uncertain'); raise
                    except Exception as exc:
                        self.store.complete_delivery(turn,chat_id,revision,batch,'uncertain')
                        log.error('send failed chat=%s exception=%s',chat_id,type(exc).__name__)
                    else: self.store.complete_delivery(turn,chat_id,revision,batch,'sent')
                immediate=True; self.first[chat_id]=self.last.get(chat_id,time.monotonic())
        except asyncio.CancelledError: raise
        except Exception as exc: log.error('worker stopped; buffer preserved chat=%s exception=%s',chat_id,type(exc).__name__)
        finally: self.first.pop(chat_id,None)

    async def shutdown(self):
        self.closed=True
        for task in self.tasks.values(): task.cancel()
        await asyncio.gather(*self.tasks.values(),return_exceptions=True)
