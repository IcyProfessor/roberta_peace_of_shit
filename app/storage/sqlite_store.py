"""Durable per-contact state; synchronous operations on the event-loop thread."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

def now(): return datetime.now(timezone.utc).isoformat()

class SQLiteStore:
    def __init__(self, path='./data/edpalm.sqlite3'):
        if str(path) != ':memory:': Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS incoming_messages(chat_id INTEGER, message_id INTEGER, raw_text TEXT, created_at TEXT, status TEXT DEFAULT 'buffered', UNIQUE(chat_id,message_id));
        CREATE TABLE IF NOT EXISTS conversation_turns(id INTEGER PRIMARY KEY, chat_id INTEGER, role TEXT, content TEXT, revision INTEGER, delivery_status TEXT, batch_message_ids TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS chat_state(chat_id INTEGER PRIMARY KEY, bot_paused INTEGER DEFAULT 0, pause_reason TEXT, customer_type TEXT DEFAULT 'unknown', country TEXT, timezone TEXT, academic_year TEXT, facts_json TEXT DEFAULT '{}', updated_at TEXT);
        CREATE TABLE IF NOT EXISTS children(id INTEGER PRIMARY KEY, chat_id INTEGER, label TEXT, current_grade INTEGER, target_grade INTEGER, completed_grade INTEGER, attends_local_school INTEGER, notes TEXT, academic_year TEXT, updated_at TEXT, UNIQUE(chat_id,label));
        CREATE TABLE IF NOT EXISTS service_requests(id INTEGER PRIMARY KEY, chat_id INTEGER, child_id INTEGER REFERENCES children(id), service_type TEXT, status TEXT DEFAULT 'active', academic_year TEXT, details TEXT, source_message_id INTEGER, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS handoffs(id INTEGER PRIMARY KEY, chat_id INTEGER, handoff_key TEXT, reason TEXT, client_consent INTEGER, summary TEXT, status TEXT, created_at TEXT, UNIQUE(chat_id,handoff_key));
        ''')
        self._ensure_columns('conversation_turns', {'sent_chunks':'INTEGER DEFAULT 0','fragments_json':'TEXT'})
        self._ensure_columns('chat_state', {'hold_notice_at':'REAL','lead_temperature':'TEXT','lead_score':'INTEGER','lead_urgency':'TEXT','lead_notes':'TEXT'})
        self._ensure_columns('chat_state', {'qualification_json':"TEXT DEFAULT '{}'"})
        # V2.1 sales funnel state: stage/readiness/objections survive restarts and
        # are stored per chat; legacy lead_* columns are kept untouched.
        self._ensure_columns('chat_state', {
            'stage':'TEXT',
            'request_kind':'TEXT',
            'readiness':'TEXT',
            'last_customer_intent':'TEXT',
            'open_questions_json':'TEXT',
            'objections_json':'TEXT',
            'next_step':'TEXT',
            'recommendation_json':'TEXT',
            'handoff_consent':'INTEGER',
        })
        self.db.execute("UPDATE conversation_turns SET delivery_status='uncertain' WHERE delivery_status='pending'")
        self.db.commit()

    def _ensure_columns(self, table, columns):
        existing={row['name'] for row in self.db.execute(f'PRAGMA table_info({table})')}
        for name, definition in columns.items():
            if name not in existing: self.db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')

    def close(self): self.db.close()
    def rows(self, sql, args=()): return [dict(r) for r in self.db.execute(sql, args)]
    def state(self, chat_id):
        self.db.execute('INSERT OR IGNORE INTO chat_state(chat_id,updated_at) VALUES (?,?)', (chat_id, now()))
        self.db.commit()
        r = self.rows('SELECT * FROM chat_state WHERE chat_id=?', (chat_id,))[0]
        r['facts'] = json.loads(r.pop('facts_json'))
        r['qualification'] = json.loads(r.pop('qualification_json', '{}') or '{}')
        r['open_questions'] = json.loads(r.pop('open_questions_json', '[]') or '[]')
        r['objections'] = json.loads(r.pop('objections_json', '[]') or '[]')
        r['recommendation'] = json.loads(r.pop('recommendation_json', '{}') or '{}')
        r['handoff_consent'] = bool(r.get('handoff_consent')) if r.get('handoff_consent') is not None else None
        r['bot_paused'] = bool(r['bot_paused'])
        return r

    def context(self, chat_id):
        r = self.state(chat_id)
        r['children'] = self.rows('SELECT * FROM children WHERE chat_id=? ORDER BY id', (chat_id,))
        for child in r['children']:
            v = child['attends_local_school']
            child['attends_local_school'] = None if v is None else bool(v)
        r['service_requests'] = self.rows('SELECT * FROM service_requests WHERE chat_id=?', (chat_id,))
        return r

    def pause(self, chat_id, paused=True, reason=None):
        self.state(chat_id)
        self.db.execute('UPDATE chat_state SET bot_paused=?, pause_reason=?, updated_at=? WHERE chat_id=?', (paused, reason, now(), chat_id))
        self.db.commit()

    def add_incoming(self, chat_id, message_id, text):
        cur = self.db.execute('INSERT OR IGNORE INTO incoming_messages(chat_id,message_id,raw_text,created_at) VALUES (?,?,?,?)', (chat_id,message_id,text,now()))
        self.db.commit()
        return cur.rowcount == 1

    def buffered(self, chat_id):
        return self.rows("SELECT * FROM incoming_messages i WHERE chat_id=? AND status='buffered' AND NOT EXISTS (SELECT 1 FROM conversation_turns t, json_each(t.batch_message_ids) j WHERE t.chat_id=i.chat_id AND t.role='assistant' AND t.delivery_status IN ('pending','uncertain','failed') AND j.value=i.message_id) ORDER BY rowid", (chat_id,))

    def pending_chats(self):
        return [r['chat_id'] for r in self.rows("SELECT DISTINCT chat_id FROM incoming_messages WHERE status='buffered'")]

    def history(self, chat_id):
        return self.rows("SELECT role,content FROM conversation_turns WHERE chat_id=? AND delivery_status='sent' ORDER BY id", (chat_id,))

    def begin_delivery(self, chat_id, revision, batch, answer, fragments=None):
        cur = self.db.execute('INSERT INTO conversation_turns(chat_id,role,content,revision,delivery_status,batch_message_ids,created_at,fragments_json) VALUES (?,?,?,?,?,?,?,?)', (chat_id,'assistant',answer,revision,'pending',json.dumps([m['message_id'] for m in batch]),now(),json.dumps(fragments or [answer],ensure_ascii=False)))
        self.db.commit()
        return cur.lastrowid

    def complete_delivery(self, turn_id, chat_id, revision, batch, status, delivered_prefix=None):
        with self.db:
            row=self.db.execute('SELECT content,fragments_json FROM conversation_turns WHERE id=?',(turn_id,)).fetchone()
            fragments=json.loads(row['fragments_json'] or '[]')
            k=(len(fragments) if status=='sent' else 0) if delivered_prefix is None else delivered_prefix
            if status == 'sent':
                answer='\n\n'.join(fragments[:k])
                self.db.execute("UPDATE conversation_turns SET role='user',content=?,delivery_status='sent',sent_chunks=? WHERE id=?", ('\n'.join(m['raw_text'] for m in batch),k,turn_id))
                self.db.execute('INSERT INTO conversation_turns(chat_id,role,content,revision,delivery_status,batch_message_ids,created_at,sent_chunks,fragments_json) VALUES (?,?,?,?,?,?,?,?,?)', (chat_id,'assistant',answer,revision,'sent',json.dumps([m['message_id'] for m in batch]),now(),k,row['fragments_json']))
                self.db.executemany("UPDATE incoming_messages SET status='processed' WHERE chat_id=? AND message_id=?", [(chat_id,m['message_id']) for m in batch])
            else:
                prefix='\n\n'.join(fragments[:k])
                self.db.execute('UPDATE conversation_turns SET content=?,delivery_status=?,sent_chunks=? WHERE id=?', (prefix,status,k,turn_id))

    def update_context(self, chat_id, source_message_id=None, children_updates=None, service_requests_updates=None, **facts):
        state = self.state(chat_id)
        qualification_updates=facts.pop('qualification_updates',None)
        if set(facts) - {'customer_type','country','timezone','academic_year','lead_temperature','lead_score','lead_urgency','lead_notes','stage','request_kind','readiness','last_customer_intent','next_step','open_questions','resolved_open_questions','objections','recommendation','handoff_consent'}: raise ValueError('Unsupported customer field')
        if 'customer_type' in facts and facts['customer_type'] not in ('new','renewal','unknown'): raise ValueError('Invalid customer type')
        if 'lead_temperature' in facts and facts['lead_temperature'] not in ('cold','warm','hot','support'): raise ValueError('Invalid lead temperature')
        if 'lead_urgency' in facts and facts['lead_urgency'] not in ('low','normal','high'): raise ValueError('Invalid lead urgency')
        if 'lead_score' in facts and (type(facts['lead_score']) is not int or not 0 <= facts['lead_score'] <= 10): raise ValueError('Invalid lead score')
        if 'lead_notes' in facts and (not isinstance(facts['lead_notes'],str) or len(facts['lead_notes'])>1000): raise ValueError('Invalid lead notes')
        if 'stage' in facts and facts['stage'] not in ('entry','qualification','needs','recommendation','objection','decision','handoff','service','closed_won','closed_lost'): raise ValueError('Invalid stage')
        if 'request_kind' in facts and facts['request_kind'] not in ('sales','support','information','complaint','mixed'): raise ValueError('Invalid request kind')
        if 'readiness' in facts and facts['readiness'] not in ('unknown','exploring','comparing','selected','ready_to_buy','declined'): raise ValueError('Invalid readiness')
        if 'last_customer_intent' in facts and (not isinstance(facts['last_customer_intent'],str) or len(facts['last_customer_intent'])>500): raise ValueError('Invalid last customer intent')
        if 'next_step' in facts and (not isinstance(facts['next_step'],str) or len(facts['next_step'])>500): raise ValueError('Invalid next step')
        if 'open_questions' in facts:
            v=facts['open_questions']
            if not isinstance(v,list) or len(v)>20 or any(not isinstance(x,str) or len(x)>300 for x in v): raise ValueError('Invalid open questions')
            facts['open_questions_json']=json.dumps(v,ensure_ascii=False); facts.pop('open_questions')
        if 'resolved_open_questions' in facts:
            resolved=facts.pop('resolved_open_questions')
            if not isinstance(resolved,list) or len(resolved)>20 or any(not isinstance(x,str) or len(x)>300 for x in resolved): raise ValueError('Invalid resolved open questions')
            existing=json.loads(self.db.execute('SELECT open_questions_json FROM chat_state WHERE chat_id=?',(chat_id,)).fetchone()[0] or '[]')
            remaining=[q for q in existing if not any(q.casefold().strip()==r.casefold().strip() for r in resolved)]
            facts['open_questions_json']=json.dumps(remaining,ensure_ascii=False)
        if 'open_questions' in facts:
            v=facts['open_questions']
            if not isinstance(v,list) or len(v)>20 or any(not isinstance(x,str) or len(x)>300 for x in v): raise ValueError('Invalid open questions')
            existing=json.loads(self.db.execute('SELECT open_questions_json FROM chat_state WHERE chat_id=?',(chat_id,)).fetchone()[0] or '[]')
            merged=list(existing)
            for q in v:
                if not any(q.casefold().strip()==e.casefold().strip() for e in merged): merged.append(q)
            facts['open_questions_json']=json.dumps(merged,ensure_ascii=False)
            facts.pop('open_questions')
        if 'recommendation' in facts:
            v=facts.pop('recommendation')
            if not isinstance(v,dict) or set(v)-{'child_label','primary_tariff','alternative_tariff','reason'} or any(not isinstance(x,str) or len(x)>500 for x in v.values()): raise ValueError('Invalid recommendation')
            existing=json.loads(self.db.execute('SELECT recommendation_json FROM chat_state WHERE chat_id=?',(chat_id,)).fetchone()[0] or '{}')
            existing.update(v)
            facts['recommendation_json']=json.dumps(existing,ensure_ascii=False)
        if 'handoff_consent' in facts and facts['handoff_consent'] not in (True,False,None): raise ValueError('Invalid handoff consent')
        if 'objections' in facts:
            v=facts['objections']
            if not isinstance(v,list) or len(v)>20 or any((not isinstance(x,dict)) or set(x)-{'text','status'} or not isinstance(x.get('text'),str) or len(x['text'])>300 or x.get('status','open') not in ('open','answered','returned') for x in v): raise ValueError('Invalid objections')
            # Merge semantics: the model lists only this turn's objections, so a
            # full replacement would silently drop unresolved ones when the
            # topic changes. New items are added; matching items update status;
            # everything else persists. Closing requires an explicit
            # status='answered' on a matching objection.
            existing=json.loads(self.db.execute('SELECT objections_json FROM chat_state WHERE chat_id=?',(chat_id,)).fetchone()[0] or '[]')
            def _match(a,b):
                ca,cb=a['text'].casefold().strip(), b['text'].casefold().strip()
                return ca==cb or (ca in cb) or (cb in ca) or _similar(ca,cb)
            def _similar(a,b):
                import difflib
                return difflib.SequenceMatcher(None,a,b).ratio() > 0.6
            merged=[dict(e) for e in existing]
            for new in v:
                target=next((e for e in merged if _match(e,new)),None)
                if target is None:
                    merged.append(dict(new))
                else:
                    target['status']=new.get('status', target.get('status','open'))
            facts.pop('objections')
            facts['objections_json']=json.dumps(merged,ensure_ascii=False)
        with self.db:
            for key, value in facts.items():
                self.db.execute(f'UPDATE chat_state SET {key}=? WHERE chat_id=?',(value,chat_id))
                if key not in ('open_questions_json','objections_json'):
                    state['facts'][key] = {'value':value,'updated_at':now(),'source_message_id':source_message_id}
            self.db.execute('UPDATE chat_state SET facts_json=?,updated_at=? WHERE chat_id=?',(json.dumps(state['facts'],ensure_ascii=False),now(),chat_id))
            if qualification_updates is not None:
                if not isinstance(qualification_updates,dict) or len(qualification_updates)>40 or any(not isinstance(k,str) or len(k)>80 or not isinstance(v,str) or len(v)>1000 for k,v in qualification_updates.items()): raise ValueError('Invalid qualification updates')
                qualification=json.loads(self.db.execute('SELECT qualification_json FROM chat_state WHERE chat_id=?',(chat_id,)).fetchone()[0] or '{}')
                qualification.update(qualification_updates)
                self.db.execute('UPDATE chat_state SET qualification_json=? WHERE chat_id=?',(json.dumps(qualification,ensure_ascii=False),chat_id))
            for update in children_updates or []:
                u = dict(update); label = u.pop('label'); child_id = u.pop('id',None)
                if set(u)-{'current_grade','target_grade','completed_grade','attends_local_school','notes','academic_year'}: raise ValueError('Unsupported child field')
                if child_id is not None and not self.db.execute('SELECT 1 FROM children WHERE id=? AND chat_id=?',(child_id,chat_id)).fetchone(): raise ValueError('Child is not in this chat')
                self.db.execute('INSERT OR IGNORE INTO children(chat_id,label,updated_at) VALUES (?,?,?)',(chat_id,label,now()))
                for key,value in u.items(): self.db.execute(f'UPDATE children SET {key}=?,updated_at=? WHERE chat_id=? AND label=?',(value,now(),chat_id,label))
            for update in service_requests_updates or []:
                u = dict(update); request_id = u.pop('id',None); label = u.pop('child_label',None)
                if label:
                    self.db.execute('INSERT OR IGNORE INTO children(chat_id,label,updated_at) VALUES (?,?,?)',(chat_id,label,now()))
                    child = self.db.execute('SELECT id FROM children WHERE chat_id=? AND label=?',(chat_id,label)).fetchone()
                    u['child_id'] = child[0]
                if u.get('child_id') is not None and not self.db.execute('SELECT 1 FROM children WHERE id=? AND chat_id=?',(u['child_id'],chat_id)).fetchone(): raise ValueError('Child is not in this chat')
                if set(u)-{'child_id','service_type','status','academic_year','details'}: raise ValueError('Unsupported request field')
                if u.get('status','active') not in ('active','deferred','cancelled','completed'): raise ValueError('Invalid service status')
                if request_id is None:
                    existing = self.db.execute('SELECT id FROM service_requests WHERE chat_id=? AND child_id IS ? AND service_type=? AND academic_year IS ?', (chat_id,u.get('child_id'),u.get('service_type'),u.get('academic_year'))).fetchone()
                    if existing: request_id=existing[0]
                    else:
                        if not u.get('service_type'): raise ValueError('service_type required')
                        request_id=self.db.execute('INSERT INTO service_requests(chat_id,service_type) VALUES (?,?)',(chat_id,u['service_type'])).lastrowid
                if not self.db.execute('SELECT 1 FROM service_requests WHERE id=? AND chat_id=?',(request_id,chat_id)).fetchone(): raise ValueError('Request is not in this chat')
                for key,value in u.items(): self.db.execute(f'UPDATE service_requests SET {key}=? WHERE id=? AND chat_id=?',(value,request_id,chat_id))
                self.db.execute('UPDATE service_requests SET source_message_id=?,updated_at=? WHERE id=?',(source_message_id,now(),request_id))
        return self.context(chat_id)

    def handoff(self, chat_id, key, reason, consent, summary, status):
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO handoffs(chat_id,handoff_key,reason,client_consent,summary,status,created_at) VALUES (?,?,?,?,?,?,?)',(chat_id,key,reason,consent,summary,status,now()))
        return self.rows('SELECT * FROM handoffs WHERE chat_id=? AND handoff_key=?',(chat_id,key))[0]
