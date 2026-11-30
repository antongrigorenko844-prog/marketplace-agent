"""AVITO two exact seller ad promotion discovery, strictly no paid writes.

Used to verify active services, actual XL quotes, current XML promotion options,
and current listing status. POST /vas/prices is quote-only (no purchase).
Never log account details, tokens or private user data.
"""
from __future__ import annotations
import json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as cp
from scripts import avito_boards_listing_20261127 as base
from scripts.apply_dq200_prices_20261120 import gh
P=ROOT/'data/avito_promotion_two_ads_20261130_probe.json'
IDS=(8608623767,8580863654)
FEED_IDS=('leoparts-avito-mechatronics-dq200-all-boards-20261130-01','leoparts-avito-electronic-boards-20261127-01')
def err(x):
    return {'type':type(x).__name__,'summary':'unavailable_or_not_authorized'}
def add_attempt(items,label,fn):
    try:items[label]={'status':'ok','data':fn()}
    except Exception as e:items[label]={'status':'failed','error':err(e)}
def pick(dic,fields):
    return {k:dic.get(k) for k in fields if k in dic}
def promo_fields():
    x=av._request('GET','/autoload/v1/user-docs/node/transmissiia_i_privod/fields',retries=1)
    names=('AdStatus','Promo','PromoManualOptions','PromoBidcorrectionsPlacement')
    return [pick(f,('tag','label','content')) for f in x.get('fields',[]) if f.get('tag') in names]
def sources():
    release=gh('GET','/releases/tags/product-photos').json()
    a=base.release_asset(release,'avito_tools_feed.xml')
    raw=base.exact_asset_bytes(a)
    _, ads=base.original_ads(raw)
    rows={}
    for fid in FEED_IDS:
        x=ET.fromstring(ads[fid])
        rows[fid]={'title':x.findtext('Title'),'price_rub':x.findtext('Price'),
            'listing_fee':x.findtext('ListingFee'),'AdStatus':x.findtext('AdStatus'),
            'Promo':x.findtext('Promo'),
            'PromoManualOptions':x.findtext('PromoManualOptions'),
            'PromoBidcorrectionsPlacement':x.findtext('PromoBidcorrectionsPlacement'),
            'xml_existing_tags':[t.tag for t in x]}
    return rows
def main():
    j={'mode':'READ_ONLY_NO_PURCHASES','requested_ids':list(IDS),
       'read_at_utc':datetime.now(timezone.utc).isoformat(),
       'billing_writes':0,'feed_writes':0,'provider_mutations':0,
       'screenshots_moscow_bid_rub':12,'screenshots_xl_rub':149,
       'not_official_minimum_or_price_quote':True}
    uid=None
    try:
        own=av._request('GET','/core/v1/accounts/self',retries=1)
        uid=own.get('id')
        j['account']={'self_success':bool(uid),'numeric_id':isinstance(uid,int)}
    except Exception as e:j['account']={'self_success':False,'error':err(e)}
    if isinstance(uid,int):
        for item_id in IDS:
            def fetch_item(item_id=item_id):
                x=av._request('GET',f'/core/v1/accounts/{uid}/items/{item_id}/',retries=1)
                return pick(x,('id','status','vas','vas_status','vasStatus','appliedVas','promotions','url','title','price'))
            add_attempt(j,str(item_id),fetch_item)
        def quote():
            x=av._request('POST',f'/core/v1/accounts/{uid}/vas/prices',json={'itemIds':list(IDS)},retries=1)
            # Strictly quote-only prices. Discard unrelated fields.
            arr=x if isinstance(x,list) else (x.get('result') or x.get('items') or x.get('data') or x.get('vas') or [])
            if isinstance(arr,dict):arr=[{'itemId':k,'vas':v} for k,v in arr.items()]
            return {'top_keys':list(x.keys()) if isinstance(x,dict) else ['list'],
                'quotes':[{'itemId':r.get('itemId') or r.get('id'),
                 'vas':[pick(z,('slug','price','priceOld','title','duration','status')) for z in (r.get('vas') or [])] if isinstance(r.get('vas'),list) else r.get('vas')}
                         for r in arr if isinstance(r,dict)] if isinstance(arr,list) else [],
                 'raw_not_logged':True}
        add_attempt(j,'vas_quote',quote)
    for item_id in IDS:
        def cpx_bid(item_id=item_id):
            x=av._request('GET',f'/cpxpromo/1/getBids/{item_id}',retries=2)
            return x
        add_attempt(j,'cpx_bid_'+str(item_id),cpx_bid)
    def cpx_batch():
        return av._request('POST','/cpxpromo/1/getPromotionsByItemIds',
                           json={'itemIDs':list(IDS)},retries=2)
    add_attempt(j,'cpx_batch',cpx_batch)
    add_attempt(j,'current_source',sources)
    add_attempt(j,'promo_schema',promo_fields)
    cp.write_json(P,j)
    cp.checkpoint([P],live=True)
    print(json.dumps({'finished':True,'account_ok':j['account']['self_success'],
       'quote_status':j.get('vas_quote',{}).get('status'),
       'item_statuses':{str(i):j.get(str(i),{}).get('status') for i in IDS}},
       ensure_ascii=False))
if __name__=='__main__':main()
