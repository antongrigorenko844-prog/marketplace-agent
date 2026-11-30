"""Read-only verification of Avito #8580863654 restored boards correction.

Check live registered autoload XML, binding, last processed Avito report and
public item metadata. No seller writes, promotions or advertising modifications.
"""
from pathlib import Path
from xml.etree import ElementTree as ET
from datetime import datetime,timezone
import os,sys,json
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh
import avito_client as av,content_pipeline as p
FID='leoparts-avito-electronic-boards-20261127-01'
AD=8580863654
FILE=ROOT/'data/avito_boards_factory_restored_20261201_readback.json'
def main():
    j={'mode':'strict_read_only','checked_at_utc':datetime.now(timezone.utc).isoformat(),
       'target_id':AD,'seller_writes':0,'feed_writes':0}
    r=gh('GET','/releases/tags/product-photos').json()
    source=b.exact_asset_bytes(b.release_asset(r,'avito_tools_feed.xml'))
    _,ads=b.original_ads(source)
    a=ET.fromstring(ads[FID])
    j['feed']={'condition':a.findtext('Condition'),'description_fragment':
      next((z for z in a.findtext('Description','').splitlines()
       if 'Все перечисленные платы' in z),''),
      'title':a.findtext('Title'),'price':a.findtext('Price'),
      'photo_count':len(a.findall('Images/Image')),
      'search_multiplier':a.findtext('PromoBidcorrectionsPlacement'),
      'manual_regions':len(a.findall('PromoManualOptions/Item')),
      'description_correct':('ОРИГИНАЛЬНЫЕ, восстановленные в заводских условиях и протестированные на автомобиле' in a.findtext('Description','')),
      'condition_correct':a.findtext('Condition')=='Б/у'}
    try:
        uid=av._request('GET','/core/v1/accounts/self',retries=1)['id']
        item=av._request('GET',f'/core/v1/accounts/{uid}/items/{AD}/',retries=1)
        j['live']={k:item.get(k) for k in ('status','url','title','price','condition','vas')}
    except Exception as exc:j['live_error_type']=type(exc).__name__
    try:
        result=b.autoload_read('/autoload/v2/items/avito_ids',params={'query':FID})
        j['binding']=[{'ad_id':x.get('ad_id'),'avito_id':x.get('avito_id')}
                       for x in result.get('items',[]) if x.get('ad_id')==FID]
    except Exception as exc:j['binding_error_type']=type(exc).__name__
    j['reports']=[]
    for mode in ('current','last_successful'):
        report={'kind':mode}
        try:
            data,items=b.report_items(mode)
            report['status']=data.get('status');report['upload_id']=data.get('upload_id')
            report['started_at']=data.get('started_at')
            report['matches']=[{'avito_id':x.get('avito_id'),
                'avito_status':x.get('avito_status'),
                'section':x.get('section'),
                'messages':[{'code':v.get('code'),'title':v.get('title')}
                            for v in (x.get('messages') or [])]}
                 for x in items if x.get('ad_id')==FID]
        except Exception as exc:report['error_type']=type(exc).__name__
        j['reports'].append(report)
    p.write_json(FILE,j);p.checkpoint([FILE],live=True)
    print(json.dumps({'feed':j['feed'],'reports':j['reports'],
        'live_status':j.get('live',{}).get('status')},ensure_ascii=False))
if __name__=='__main__':main()
