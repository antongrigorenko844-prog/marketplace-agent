"""Read-only receipt for two specific Avito DQ200 XML regional minimums.
No writes to seller, pricing, ads or external marketing.
"""
import json,os,sys
from pathlib import Path
from datetime import datetime,timezone
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh
import avito_client as av, content_pipeline as p
OUT=ROOT/'data/avito_two_dq200_regional_readback_20261130.json'
TARGETS={
'leoparts-avito-mechatronics-dq200-all-boards-20261130-01':(8608623767,1100),
'leoparts-avito-electronic-boards-20261127-01':(8580863654,690)}
def redacted_error(x):return {'error_type':type(x).__name__}
def main():
    r={'mode':'strict_read_only','checked_at_utc':datetime.now(timezone.utc).isoformat(),
       'seller_writes':0,'targets':{},'autoload_reports':[]}
    rel=gh('GET','/releases/tags/product-photos').json()
    src=b.exact_asset_bytes(b.release_asset(rel,'avito_tools_feed.xml'))
    _,ads=b.original_ads(src)
    r['feed_status']='parsed'
    for key,(adid,min_penny) in TARGETS.items():
        ad=ET.fromstring(ads[key])
        opt=ad.find('PromoManualOptions')
        bids={}
        for item in opt.findall('Item') if opt is not None else []:
            name=item.findtext('Region')
            bids[name]=int(item.findtext('Bid'))
        try:
            active=av._request('GET',f'/cpxpromo/1/getBids/{adid}',retries=2)
            api_state={'actionTypeID':active.get('actionTypeID'),
                       'selectedType':active.get('selectedType'),
                       'minBidPenny':active.get('manual',{}).get('minBidPenny'),
                       'manualBidPenny':active.get('manual',{}).get('bidPenny')}
        except Exception as e:
            api_state=redacted_error(e)
        try:
            mapping=b.autoload_read('/autoload/v2/items/avito_ids',params={'query':key})
            bind=[q.get('avito_id') for q in mapping.get('items',[]) if q.get('ad_id')==key]
        except Exception as e:bind=[]
        r['targets'][str(adid)]={'title':ad.findtext('Title'),'price':ad.findtext('Price'),
           'feed_id':key,'manual':ad.findtext('Promo')=='Manual',
           'regions_count':len(bids),'unique_regions':len(set(bids)),
           'moscow_min_bid_penny':bids.get('Москва'),
           'moscow_min_bid_exact':bids.get('Москва')==min_penny,
           'all_bids_positive':all(x>0 for x in bids.values()),
           'search_multiplier':ad.findtext('PromoBidcorrectionsPlacement'),
           'XL_not_modified_by_feed':ad.findtext('AdStatus')=='Free',
           'linked_ad_ids':bind,'api_current':api_state}
    for kind in ('current','last_successful'):
        row={'kind':kind}
        try:
            report,items=b.report_items(kind)
            row['status']=report.get('status')
            row['upload_id']=report.get('upload_id')
            row['started_at']=report.get('started_at')
            row['matches']=[]
            for it in items:
                if str(it.get('ad_id')) not in TARGETS:continue
                row['matches'].append({'ad_id':it.get('ad_id'),
                  'avito_id':it.get('avito_id'),'avito_status':it.get('avito_status'),
                  'section':it.get('section'),
                  'messages':[{'code':m.get('code'),'description':str(m.get('description') or '')[:260]}
                              for m in (it.get('messages') or [])]})
        except Exception as e:row['error']=redacted_error(e)
        r['autoload_reports'].append(row)
    p.write_json(OUT,r);p.checkpoint([OUT],live=True)
    print(json.dumps({'status':'read_only_report_created','counts':{k:v['regions_count'] for k,v in r['targets'].items()},
                     'upload':[x.get('status') for x in r['autoload_reports']]},ensure_ascii=False))
if __name__=='__main__':main()
