import json
import re
import sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
EXPANSIONS={'огэ':'гиа выпускной 9 экзамен','егэ':'гиа выпускной 11 экзамен','тьютор':'наставник сопровождение','куратор':'наставник','семейн':'аттестация переход','заочн':'аттестация переход','прикреп':'аттестация','экстерн':'ускоренное два класса','маткапитал':'материнский капитал','списал':'ошибка оплата платеж','списан':'ошибка оплата платеж','передум':'отказ','дорого':'отказ стоимость','заграниц':'граница страна'}

def tokens(text):
    words=re.findall(r'[а-яёa-z0-9]+',text.lower().replace('ё','е'))
    return [w[:max(4,len(w)-2)] if len(w)>5 else w for w in words]

class KnowledgeRetriever:
    def __init__(self, playbook_path=None, catalog_path=None, allow_test_fixtures=False):
        self.records=[json.loads(line) for line in Path(playbook_path or ROOT/'knowledge/consultation_playbook.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE VIRTUAL TABLE guidance USING fts5(text)')
        for r in self.records: self.db.execute('INSERT INTO guidance(text) VALUES (?)',(' '.join(tokens(json.dumps(r,ensure_ascii=False))),))
        path=Path(catalog_path or ROOT/'knowledge/product_catalog.json')
        catalog=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        if isinstance(catalog,dict): catalog=catalog.get('products',catalog.get('records',[]))
        self.catalog=[r for r in catalog if r.get('approval_status')=='approved' and (allow_test_fixtures or not r.get('test_only'))]

    def search_consultation_guidance(self, query, topic_id=None, customer_type=None, limit=5):
        expanded=query.lower()
        for key,value in EXPANSIONS.items():
            if key in expanded: expanded+=' '+value
        match=' OR '.join('"'+t+'"*' for t in set(tokens(expanded)))
        ranked=[r[0]-1 for r in self.db.execute('SELECT rowid FROM guidance WHERE guidance MATCH ? ORDER BY rank',(match,))] if match else []
        if topic_id: ranked += [i for i,r in enumerate(self.records) if r.get('topic_id')==topic_id and i not in ranked]
        result=[]
        for i in ranked:
            r=dict(self.records[i])
            if topic_id and r.get('topic_id')!=topic_id: continue
            r.update(current_product_terms_verified=False,use='consultation_guidance_only')
            if customer_type in ('new','renewal') and r.get('kind')=='overview': r.pop('renewal' if customer_type=='new' else 'new_customer',None)
            result.append(r)
            if len(result)>=limit: break
        return result

    def search_school_knowledge(self, query, grade=None, service_type=None, academic_year=None):
        # Search public content, never provenance IDs, timestamps or approval text.
        # Explicit filters narrow relevance; they must not bypass a named tariff.
        normalized=query.lower().replace('ё','е')
        year_match=re.search(r'\b(20\d{2})\s*[/–-]\s*(20\d{2}|\d{2})\b',normalized)
        if academic_year is None and year_match:
            academic_year=year_match[1]+'/'+(year_match[2] if len(year_match[2])==4 else '20'+year_match[2])
        if academic_year is None:
            single_year=re.search(r'\b20\d{2}\b',normalized)
            if single_year: academic_year=single_year[0]
        query_grades={int(g) for g in re.findall(r'(?<!\d)(1[01]|[1-9])\s*(?:[-–]?(?:й|м|ом|го)\s*)?класс',normalized)}
        generic=set(tokens('цена цены стоимость стоит сколько тариф тарифы класс классы обучение школа условия расскажите подскажите пожалуйста для на в с по и или мне нас у что входит год учебный хочу узнать какой какая какие ребенок ребенка детей'))
        query_terms={t for t in tokens(normalized) if not t.isdigit() and t not in generic}
        families={family for stem,family in [('базов','basic'),('классн','class'),('персональ','personal')] if stem in normalized}
        requested_end=8 if 'август' in normalized or 'весь год' in normalized else 5 if re.search(r'\bма[йя]\b',normalized) else None
        gia='without_gia' if re.search(r'без\s+гиа',normalized) else 'with_gia' if re.search(r'с\s+гиа',normalized) else None
        matches=[]
        for r in self.catalog:
            if grade is not None and grade not in r.get('grades',[r.get('grade')]): continue
            if query_grades and not query_grades.intersection(r.get('grades',[r.get('grade')])): continue
            if service_type and r.get('service_type')!=service_type: continue
            if academic_year and r.get('academic_year')!=academic_year: continue
            if r.get('approval_scope')=='user_authorized_public_website' and not (r.get('price') is not None or r.get('description') or r.get('services')): continue
            if families and r.get('tariff_family') not in families: continue
            if requested_end and r.get('access_until_month')!=requested_end: continue
            if gia and r.get('gia_variant')!=gia: continue
            searchable=' '.join(str(r.get(k) or '') for k in ('name','description','services','service_type'))
            if query_terms and not families and not query_terms.intersection(tokens(searchable)): continue
            if not query_terms and not normalized.strip() and not (grade is not None or service_type or academic_year): continue
            matches.append(r)
        return {'verified_fact_found':bool(matches),'verified_price_found':any(r.get('price') is not None and r.get('price_status')!='conflicting_public_cards' for r in matches),'records':matches,'instruction':'Use only approved facts within their approval_scope. Public website authorization is not individual school approval. Respect unknown academic_year, USD, annual payment_period, access_until_month and price_qualifier=from. A null/conflicting price is unknown: evidence contains conflicting observations, not a payable offer. If absent, do not invent prices, discounts, schedules, URLs or terms; offer verification.'}
