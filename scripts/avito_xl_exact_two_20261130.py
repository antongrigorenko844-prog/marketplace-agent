"""One-time, guarded 7-day XL purchase for ONLY two owner-specified Avito ads.

Owner explicitly authorized 2026-11-30:
  8608623767, 8580863654
Quote maximum exactly 149 RUB per listing, 298 total. Never purchase x2_7.
No user listing content, source feed, price, image, address or title changes.
Each purchase intent is persisted BEFORE external PUT, preventing retry/double bill.
"""
from __future__ import annotations
import json,os,sys
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));os.chdir(ROOT)
import avito_client as av
import content_pipeline as p
from scripts import avito_boards_listing_20261127 as base
OUT=ROOT/'data/avito_xl_exact_two_20261130_receipt.json'
IDS=(8608623767,8580863654)
MAX_RUB=149
def now():return datetime.now(timezone.utc).isoformat()
def require(ok,message):
    if not ok:raise ValueError(message)
def safe(result): return {'type':type(result).__name__}
def save(state):
    state['updated_at']=now()
    p.write_json(OUT,state)
    p.checkpoint([OUT],live=True)
    print(json.dumps({'xl_progress':[(i,state['items'][str(i)].get('status')) for i in IDS]},
                     ensure_ascii=False),flush=True)
def get_user():
    x=av._request('GET','/core/v1/accounts/self',retries=1)
    require(type(x.get('id'))==int,'Authorized account missing')
    return x['id']
def live(uid,item_id):
    x=av._request('GET',f'/core/v1/accounts/{uid}/items/{item_id}/',retries=1)
    require(x.get('status')=='active','Ad not active')
    return x
def quoted(uid):
    data=av._request('POST',f'/core/v1/accounts/{uid}/vas/prices',json={'itemIds':list(IDS)},retries=1)
    require(isinstance(data,list),'VAS quote did not return expected list')
    out={}
    for entry in data:
        ident=entry.get('itemId')
        if ident not in IDS:continue
        xl=[v for v in (entry.get('vas') or []) if v.get('slug')=='xl']
        require(len(xl)==1,'XL not independently quoted for '+str(ident))
        price=xl[0].get('price')
        require(type(price) in (int,float) and price<=MAX_RUB and price>0,
                'XL price exceeds owner screenshot cost for '+str(ident))
        out[int(ident)]=price
    require(set(out)==set(IDS),'Missing either ad in quotes')
    return out
def main():
    require(os.environ.get('GITHUB_REF')=='refs/heads/main','Main branch only')
    p.current_main()
    if OUT.exists():
        state=json.loads(OUT.read_text(encoding='utf-8'))
    else:
        state={'request':'owner explicitly approved XL for seven days on two exact ads',
          'created_at':now(),'items':{str(i):{'status':'not_attempted'} for i in IDS},
          'other_ad_mutations':0,'feed_mutations':0,'other_vas_purchases':0}
    require(set(state.get('items',{}))==set(map(str,IDS)),'Operation ledger scope changed')
    uid=get_user()
    quotes=quoted(uid)
    state['verified_quoted_rub']={str(k):v for k,v in quotes.items()}
    state['verified_total_rub']=sum(quotes.values())
    require(state['verified_total_rub']<=298,'Total owner XL price ceiling exceeded')
    for item_id in IDS:
        key=str(item_id)
        record=state['items'][key]
        current=live(uid,item_id)
        active=current.get('vas') or []
        # Do not buy XL twice, even when an old ambiguous intent exists.
        if any((z.get('slug') or z.get('id') or z.get('name'))=='xl'
               for z in active if isinstance(z,dict)):
            record.update(status='already_active',seen_at=now())
            save(state)
            continue
        if record['status']!='not_attempted':
            record['current_vas_appears_empty']=True
            record['status']='ambiguous_previous_attempt_no_retry'
            save(state)
            continue
        record.update(status='purchase_intent_persisted',
                      price_rub=quotes[item_id],intent_at=now())
        save(state)
        # No automatic retries on an ambiguous payment. Only one request.
        try:
            result=av._request('PUT',f'/core/v2/items/{item_id}/vas/',
                               json={'slugs':['xl']},retries=1)
            op=(result.get('xl') or {}).get('operationId') if isinstance(result,dict) else None
            if op is not None:
                record.update(status='ordered_pending_activation',
                              operation_id=op,api_accepted_at=now())
            else:
                record.update(status='attempt_result_ambiguous_no_retry',
                              api_accepted_at=now(),response_keys=list(result.keys()) if isinstance(result,dict) else [])
        except Exception as exc:
            record.update(status='attempt_result_ambiguous_no_retry',
                          request_error_type=type(exc).__name__)
        save(state)
        try:
            after=live(uid,item_id)
            record['post_purchase_vas']=[
                {k:it.get(k) for k in ('slug','id','name','title','status','startTime','endTime') if k in it}
                for it in (after.get('vas') or []) if isinstance(it,dict)]
            if any((it.get('slug') or it.get('id') or it.get('name'))=='xl'
                   for it in (after.get('vas') or []) if isinstance(it,dict)):
                record['status']='xl_active_readback_verified'
        except Exception as e:
            record['post_purchase_readback_error_type']=type(e).__name__
        save(state)
    print('Guarded purchase sequence complete; no repeat billing attempts.')
if __name__=='__main__':
    main()
