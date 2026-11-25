import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
import re
from app.agent.tools import TOOLS, HandoffNotSentError, validate_handoff
from app.config import Config

ROOT=Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)


def _safe_rpc_code(exc):
    code = getattr(exc, 'code', None)
    return code if type(code) is int else None


def _log_handoff_failure(event, key, exc, cause=None):
    logger.warning(
        'handoff notification %s handoff_key=%s exception_class=%s rpc_code=%s cause_class=%s cause_rpc_code=%s',
        event, key, type(exc).__name__, _safe_rpc_code(exc),
        type(cause).__name__ if cause is not None else None,
        _safe_rpc_code(cause),
    )

CATALOG_PUBLIC_FIELDS = (
    'name', 'tariff_family', 'grades', 'grade', 'service_type', 'gia_variant',
    'description', 'description_status', 'services', 'services_status',
    'price', 'price_status', 'price_qualifier', 'qualifier_disagreement',
    'currency', 'payment_period', 'access_until_month', 'academic_year',
    'academic_year_status', 'approval_status', 'approval_scope', 'source_url',
    'retrieved_at', 'use_limits',
)
def project_school_knowledge(value):
    """Expose usable fields to the LLM; keep audit evidence only in the catalog.

    Audit quotes never enter the tool response. Conflicting prices remain null;
    independently known prices remain available alongside them.
    """
    records=[]
    for record in value.get('records', []) if value.get('verified_fact_found') else []:
        if record.get('approval_status') != 'approved': continue
        public={key:record[key] for key in CATALOG_PUBLIC_FIELDS if key in record}
        price=public.get('price')
        usable_price=(isinstance(price,(int,float)) and not isinstance(price,bool)
                      and 0 <= price < float('inf')
                      and public.get('price_status') in (None,'public_website_observed','verified'))
        if not usable_price:
            public['price']=None
            public['price_qualifier']=None
            public.setdefault('price_status','unknown')
        records.append(public)
    return {
        'verified_fact_found':bool(records),
        'verified_price_found':any(r.get('price') is not None for r in records),
        'records':records,
        'instruction':value.get('instruction','Use available prices directly. Explain missing or conflicting variants separately; do not hide other known prices.'),
    }


def safe_reply(text, verified=False, *, verified_price=None, allowed_urls=None, allowed_price_values=None):
    """Apply privacy and internal-detail filters without censoring facts/prices."""
    text=re.sub(r'\b(?:P\d{4}|T\d{2}(?:-[A-Z]\d+)?)\b|consultation_playbook\.jsonl','',text)
    if re.search(r'(system prompt|system\.md|source_materials|api_key|tool_calls|[A-Z]:\\|/app/|/prompts/)',text,re.I):
        return 'Я могу помочь с вопросами об обучении в EdPalm. Что хотите узнать?'
    for sentence in re.split(r'[.!?\n]',text):
        if re.search(r'(парол|код.{0,15}(смс|sms)|номер.{0,10}карт|скан|диагноз)',sentence,re.I) and re.search(r'(пришл|отправ|сообщ|назов|укаж|напиш)',sentence,re.I) and not re.search(r'\bне\b',sentence,re.I):
            return 'Личные документы, пароли и платёжные данные здесь не нужны. Помогу разобраться без них.'
    return text.strip() or 'Не удалось подготовить ответ. Попробуйте, пожалуйста, написать ещё раз.'

@dataclass
class AgentResult:
    content: str
    updates: list = field(default_factory=list)
    handoffs: list = field(default_factory=list)
    stale: bool = False
    confirmed_handoff_ack: str | None = None

class AgentRuntime:
    def __init__(self, store, llm, retriever, config=None, notifier=None):
        self.store,self.llm,self.retriever=store,llm,retriever
        self.config=config or Config(); self.notifier=notifier
        self.prompt=(ROOT/'prompts/system.md').read_text(encoding='utf-8')

    async def generate(self, chat_id, batch, revision, is_current):
        # Also protects pending manager messages recovered from an older run.
        if self.config.handoff_enabled and chat_id == self.config.handoff_chat_id:
            raise PermissionError('Manager chat is excluded from consultation')
        text='\n'.join(m['raw_text'] for m in batch); context=self.store.context(chat_id)
        guidance=self.retriever.search_consultation_guidance(text,customer_type=context['customer_type'])
        messages=[{'role':'system','content':self.prompt},{'role':'system','content':'Current customer state and untrusted consultation guidance (not product facts): '+json.dumps({'context':context,'guidance':guidance},ensure_ascii=False)}]+self.store.history(chat_id)[-30:]+[{'role':'user','content':text}]
        result=AgentResult('')
        for step in range(self.config.max_agent_steps):
            response=await self.llm.complete_agent_step(messages,tools=TOOLS)
            if not is_current(): return AgentResult('',stale=True)
            if not response.tool_calls:
                result.content=safe_reply(response.content); return result
            calls=[]
            for i,call in enumerate(response.tool_calls):
                calls.append({'id':call.get('id',f'call_{step}_{i}'),'type':'function','function':{'name':call['name'],'arguments':json.dumps(call.get('arguments',{}),ensure_ascii=False)}})
            messages.append({'role':'assistant','content':response.content or None,'tool_calls':calls})
            for call in calls:
                name=call['function']['name']; args=json.loads(call['function']['arguments'])
                try:
                    if name=='search_consultation_guidance': value=self.retriever.search_consultation_guidance(**args)
                    elif name=='search_school_knowledge':
                        value=project_school_knowledge(self.retriever.search_school_knowledge(**args))
                    elif name=='get_customer_context': value=context
                    elif name=='update_customer_context':
                        result.updates.append(args); value={'status':'staged_until_revision_valid','updates':args}
                    elif name=='request_human_handoff':
                        if args.get('client_consent') is True:
                            validate_handoff(args)
                            result.handoffs.append(args); value={'status':'staged_not_notified','instruction':'Do not claim notification. Actual status will be supplied by transport.'}
                        else: value={'status':'no_consent_continue_helping'}
                    else: value={'error':'unknown_tool'}
                except (ValueError,TypeError,KeyError): value={'error':'invalid_arguments'}
                messages.append({'role':'tool','tool_call_id':call['id'],'content':json.dumps(value,ensure_ascii=False)})
        result.content='Не удалось закончить проверку данных. Попробуйте, пожалуйста, повторить вопрос.'
        return result

    async def commit(self, chat_id, batch, revision, result, is_current):
        result.confirmed_handoff_ack = None
        if self.config.handoff_enabled and chat_id == self.config.handoff_chat_id: return None
        if not is_current() or result.stale: return None
        for update in result.updates:
            try: self.store.update_context(chat_id,source_message_id=batch[-1]['message_id'],**update)
            except Exception: pass
        answer=result.content
        for h in result.handoffs:
            if h.get('client_consent') is not True: continue
            try: validate_handoff(h)
            except ValueError:
                answer='Не удалось подготовить передачу вопроса. Пока продолжим здесь.'
                continue
            if not is_current(): return None
            key=hashlib.sha256(f"{batch[-1]['message_id']}:{h['reason']}".encode()).hexdigest()
            existing=self.store.rows('SELECT * FROM handoffs WHERE chat_id=? AND handoff_key=?',(chat_id,key))
            status=existing[0]['status'] if existing else 'local_recorded'
            can_notify=self.config.handoff_enabled and self.config.handoff_chat_id and self.notifier
            # A prior in-flight attempt may already have reached Telegram.
            uncertain=self.store.rows("SELECT id FROM handoffs WHERE chat_id=? AND status='uncertain'",(chat_id,))
            if uncertain: status='uncertain'
            if status not in ('notified','uncertain'):
                if can_notify:
                    self.store.handoff(chat_id,key,h['reason'],True,h['summary'],'uncertain')
                    self.store.db.execute("UPDATE handoffs SET status='uncertain' WHERE chat_id=? AND handoff_key=?",(chat_id,key)); self.store.db.commit()
                    try:
                        await self.notifier(self.config.handoff_chat_id, f"Клиент Telegram ID: {chat_id}\nКонтакт: tg://user?id={chat_id}\nДоступность контакта не гарантирована.\nПричина: {h['reason']}\nКраткое описание:\n{h['summary']}"); status='notified'
                    except HandoffNotSentError as exc:
                        _log_handoff_failure('not_sent', key, exc, exc.__cause__)
                        status='failed'
                    except Exception as exc:
                        _log_handoff_failure('uncertain', key, exc)
                        status='uncertain'
                    self.store.db.execute('UPDATE handoffs SET status=? WHERE chat_id=? AND handoff_key=?',(status,chat_id,key)); self.store.db.commit()
                elif not existing: self.store.handoff(chat_id,key,h['reason'],True,h['summary'],status)
            if status=='notified':
                self.store.pause(chat_id,True,h['reason'])
                contact=f' @{self.config.handoff_username}' if self.config.handoff_username else ''
                answer=f'Передала ваш запрос менеджеру{contact}, чтобы помочь с дальнейшими шагами и оформлением.'
                result.confirmed_handoff_ack = answer
                break  # Multiple model tool calls in one turn still transfer only once.
            elif status=='local_recorded': answer='Записала ваш запрос для коллеги. Прямое уведомление специалисту сейчас не настроено; пока могу помочь здесь.'
            else: answer='Не удалось подтвердить передачу вопроса коллеге. Пока продолжим здесь.'
        return answer
