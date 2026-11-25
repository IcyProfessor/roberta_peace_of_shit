import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from openai import AsyncOpenAI
from app.config import Config

log = logging.getLogger(__name__)

@dataclass
class LLMResponse:
    content: str = ''
    tool_calls: list = field(default_factory=list)
    raw: object = None

class LLMClient:
    def __init__(self, config=None, client=None):
        self.config = config or Config.from_env()
        self.client = client or AsyncOpenAI(api_key=self.config.api_key, base_url=self.config.base_url, timeout=self.config.llm_timeout_seconds, max_retries=0)
        self.capability = 'native_tools'

    async def close(self): await self.client.close()

    async def complete_agent_step(self, messages, tools=None):
        attempt=0
        fallback_used=False
        while True:
            kwargs = dict(model=self.config.model, messages=messages, max_completion_tokens=650)
            if tools and self.capability == 'native_tools': kwargs['tools']=tools
            elif tools:
                kwargs['messages'] = [dict(m) for m in messages if m['role'] != 'tool' and not m.get('tool_calls')]
                kwargs['messages'].append({'role':'system','content':'Return JSON only: {"content":"reply", "tool_calls":[{"name":"tool name","arguments":{}}]}. Tools: '+json.dumps(tools,ensure_ascii=False)+'\nResults: '+json.dumps([m for m in messages if m['role']=='tool'],ensure_ascii=False)})
            try:
                started = time.monotonic()
                response = await asyncio.wait_for(self.client.chat.completions.create(**kwargs), self.config.llm_timeout_seconds)
                elapsed = time.monotonic() - started
                usage = getattr(response, 'usage', None)
                log.info('llm call completed attempt=%d elapsed_seconds=%.3f input_tokens=%s output_tokens=%s', attempt + 1, elapsed, getattr(usage, 'prompt_tokens', None), getattr(usage, 'completion_tokens', None))
                m = response.choices[0].message
                calls = [{'id':t.id,'name':t.function.name,'arguments':json.loads(t.function.arguments)} for t in (getattr(m,'tool_calls',None) or [])]
                text = m.content or ''
                if self.capability == 'json_actions':
                    try:
                        obj=json.loads(text.strip().removeprefix('```json').removesuffix('```').strip())
                        text=obj.get('content',''); calls=obj.get('tool_calls',[])
                    except (ValueError,AttributeError): calls=[]
                return LLMResponse(text,calls,response)
            except Exception as exc:
                log.warning('llm call failed attempt=%d exception=%s', attempt + 1, type(exc).__name__)
                status=getattr(exc,'status_code',None)
                if status in (400,404,422) and tools and self.capability=='native_tools':
                    self.capability='json_actions'
                    if fallback_used: raise
                    fallback_used=True
                    continue
                transient=isinstance(exc,(TimeoutError,ConnectionError)) or type(exc).__name__ in ('APITimeoutError','APIConnectionError') or status==429 or (status is not None and status>=500)
                if not transient or attempt>=self.config.max_llm_retries: raise
                await asyncio.sleep(min(0.25 * 2**attempt,2))
                attempt+=1

async def generate_reply(history):
    client=LLMClient()
    try: return (await client.complete_agent_step(history)).content
    finally: await client.close()
