"""Schemas omit chat_id: a model cannot choose another contact."""
def tool(name, properties, required=()):
    return {'type':'function','function':{'name':name,'description':name.replace('_',' '),'parameters':{'type':'object','properties':properties,'required':list(required),'additionalProperties':False}}}

S={'type':'string'}

class HandoffNotSentError(Exception):
    """A definite pre-send failure; retry cannot duplicate a notification."""


def validate_handoff(args):
    for key, limit in (('reason', 300), ('summary', 2500)):
        value = args.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError('Invalid handoff ' + key)

TOOLS=[
    tool('search_consultation_guidance',{'query':S,'topic_id':S,'customer_type':S},['query']),
    tool('search_school_knowledge',{'query':S,'grade':{'type':'integer'},'service_type':S,'academic_year':S},['query']),
    tool('get_customer_context',{}),
    tool('update_customer_context',{'customer_type':S,'country':S,'timezone':S,'academic_year':S,'children_updates':{'type':'array','items':{'type':'object','properties':{k:({'type':['integer','null']} if 'grade' in k else {'type':['boolean','null']} if k=='attends_local_school' else S) for k in ['label','current_grade','target_grade','completed_grade','attends_local_school','notes','academic_year']}}},'service_requests_updates':{'type':'array','items':{'type':'object','properties':{'id':{'type':'integer'},'child_label':S,'service_type':S,'status':{'type':'string','enum':['active','deferred','cancelled','completed']},'academic_year':S,'details':S}}}}),
    tool('request_human_handoff',{'reason':{'type':'string','minLength':1,'maxLength':300},'summary':{'type':'string','minLength':1,'maxLength':2500},'client_consent':{'type':'boolean'}},['reason','summary','client_consent']),
]
TOOLS[-1]['function']['description'] = ('Request transfer to the configured manager only with contextual client consent. '
    'Readiness to buy is not payment success or automatically consent: ask one natural permission question if needed. '
    'Summary must concisely label situation/stage, needs per child, agreed option/tariff and verified public terms '
    '(currency, period, from qualifier, year uncertainty), unresolved questions and next action. '
    'Mark unknown facts unknown. No transcripts, passwords, codes, card data or sensitive documents. '
    'Transport adds the actual customer contact; do not invent contacts. Recipient is fixed by configuration. '
    'Staging is not notification; never claim transfer before confirmed sending.')
