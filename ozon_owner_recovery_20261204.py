"""Exact four-SKU owner-authorized restoration, independent of prior promo scope."""
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import json
from ozon_promo_batch import scope_digest

DECISION_ID = 'ozon-owner-recovery-20261204'
BASELINE_COMMIT = '30038d98854d21850549f88cbae9ea67b1242c44'
BEFORE_COMMIT = '186e76e26a71fd7fb85250fd06490a1dc60b63c3'
FIXED_SCOPE = {
    '0AM325467J': {'product_id':2646654575,'expected_current_price':1843,'target_price':1850,'old_price':3500},
    '122390AKAF': {'product_id':3243081282,'expected_current_price':1757,'target_price':1850,'old_price':2500},
    'gidroakkumulyator-orig': {'product_id':6287286253,'expected_current_price':8540,'target_price':8850,'old_price':12000},
    'prokladka-vtulki-verh-dq200': {'product_id':6447289548,'expected_current_price':940,'target_price':950,'old_price':0},
}
DEFAULT_PLAN=Path(__file__).resolve().parent/'data/ozon_owner_recovery_20261204/approved_plan.json'

def _money(value):
    if value is None or isinstance(value,bool):raise ValueError('Invalid recovery money')
    try:v=Decimal(str(value))
    except (InvalidOperation,ValueError):raise ValueError('Invalid recovery money') from None
    if not v.is_finite() or v<0:raise ValueError('Invalid recovery money')
    return v

def expected_before_fields(sku):
    x=FIXED_SCOPE[sku]
    return {'price':x['expected_current_price'],'min_price':x['expected_current_price'],
            'old_price':x['old_price'],'currency_code':'RUB',
            'auto_action_enabled':False,'auto_add_to_ozon_actions_list_enabled':False}

def build_approved_plan(approval_reference):
    plan={'schema_version':1,'decision_id':DECISION_ID,'approved':True,'enabled':True,
          'approvalReference':approval_reference,
          'approval_scope':'Restore only the four seller prices changed since 2026-12-01 to the exact historical values; set minimum to restored price. Preserve old_price, currency, auto flags, content and stock. No promotion activation or deactivation.',
          'source':{'baseline_commit':BASELINE_COMMIT,'before_commit':BEFORE_COMMIT,
                    'baseline_file':'data/ozon_products.json'},'items':[]}
    for sku,x in FIXED_SCOPE.items():
        plan['items'].append({'sku':sku,'product_id':x['product_id'],
            'expected_current_price':x['expected_current_price'],'before_price':x['expected_current_price'],
            'target_price':x['target_price'],'experiment_floor_rub':x['target_price'],
            'expected_before_fields':expected_before_fields(sku),'allowed_action_ids':[],
            'initial_verified':None,'last_verified':None,'requests':[]})
    plan['scope_sha256']=scope_digest(plan)
    validate_approved_plan(plan)
    return plan

def validate_approved_plan(plan):
    if (not isinstance(plan,dict) or plan.get('schema_version')!=1 or plan.get('decision_id')!=DECISION_ID
            or plan.get('approved') is not True or not isinstance(plan.get('enabled'),bool)):
        raise ValueError('Exact owner recovery approval required')
    if not isinstance(plan.get('approvalReference'),str) or not plan['approvalReference'].strip():
        raise ValueError('Missing owner recovery authorization')
    if plan.get('source',{}).get('baseline_commit')!=BASELINE_COMMIT or plan.get('source',{}).get('before_commit')!=BEFORE_COMMIT:
        raise ValueError('Recovery historical evidence changed')
    rows=plan.get('items')
    if not isinstance(rows,list) or len(rows)!=4 or {r.get('sku') for r in rows}!=set(FIXED_SCOPE):
        raise ValueError('Recovery scope must contain the exact four SKUs')
    for row in rows:
        sku=row['sku'];x=FIXED_SCOPE[sku]
        if row.get('product_id')!=x['product_id']:raise ValueError('Recovery identity mismatch')
        for field in ('expected_current_price','before_price','target_price','experiment_floor_rub'):
            expected=x['expected_current_price'] if field in ('expected_current_price','before_price') else x['target_price']
            if _money(row.get(field))!=expected:raise ValueError('Recovery price outside exact historical scope')
        if row.get('expected_before_fields')!=expected_before_fields(sku) or row.get('allowed_action_ids')!=[]:
            raise ValueError('Recovery preservation or action scope changed')
    if plan.get('scope_sha256')!=scope_digest(plan):raise ValueError('Recovery approval digest mismatch')
    return True

def load_approved_plan(path=None):
    plan=json.loads(Path(path or DEFAULT_PLAN).read_text())
    validate_approved_plan(plan)
    return plan

def exact_payload(sku):
    x=FIXED_SCOPE[sku]
    return {'prices':[{'offer_id':sku,'product_id':x['product_id'],
        'price':str(x['target_price']),'min_price':str(x['target_price']),
        'old_price':str(x['old_price']),'currency_code':'RUB',
        'auto_action_enabled':'DISABLED','auto_add_to_ozon_actions_list_enabled':'DISABLED'}]}

def validate_recovery_request(item,operation,path,payload,*,now=None):
    """The driver must freshly read and record exact current values before each request."""
    sku=item.get('sku')
    if sku not in FIXED_SCOPE or operation!='price' or path!='/v1/product/import/prices':
        raise ValueError('Recovery permits only exact price imports')
    if payload!=exact_payload(sku):raise ValueError('Recovery payload differs from fixed restoration')
    state=item.get('last_verified') or item.get('initial_verified')
    if not isinstance(state,dict) or state.get('decision_id')!=DECISION_ID or state.get('verified') is not True or not state.get('source'):
        raise ValueError('Recovery needs a verified fresh observation')
    try:observed=datetime.fromisoformat(str(state.get('observed_at','')).replace('Z','+00:00'))
    except ValueError:raise ValueError('Recovery observation timestamp missing') from None
    now=now or datetime.now(timezone.utc)
    if observed.tzinfo is None or not 0<=(now-observed).total_seconds()<=300:
        raise ValueError('Recovery observation is stale or in the future')
    fields=state.get('fields') or {}
    for key,wanted in expected_before_fields(sku).items():
        actual=fields.get(key)
        if key in ('price','min_price','old_price'):
            if _money(actual)!=wanted:raise ValueError('Recovery current price fields drifted')
        elif isinstance(wanted,bool):
            normalized={'ENABLED':True,'DISABLED':False}.get(actual,actual) if isinstance(actual,str) else actual
            if normalized is not wanted:raise ValueError('Recovery current auto flags drifted')
        elif actual!=wanted:raise ValueError('Recovery current currency drifted')
    return True

def recorded_runtime(plan,sku,observation):
    """Build one request record from fresh, persisted pre-write evidence."""
    validate_approved_plan(plan)
    runtime=deepcopy(plan)
    item=next(r for r in runtime['items'] if r['sku']==sku)
    item['last_verified']=deepcopy(observation)
    payload=exact_payload(sku)
    validate_recovery_request(item,'price','/v1/product/import/prices',payload)
    from ozon_control_guard import payload_digest
    record={'request_id':'restore-'+sku,'sku':sku,'operation':'price','action_id':None,
            'path':'/v1/product/import/prices','payload':payload,'payload_sha256':payload_digest(payload)}
    item['requests']=[record]
    return runtime,record
