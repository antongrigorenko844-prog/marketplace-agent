"""Read-only verification of specific unified DQ200 Avito listing and recent autoload.

No mutations to seller, photos, prices, feeds or ads. Produces dated proof.
"""
import json, os, sys
from pathlib import Path
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as base
from scripts import avito_mechatronics_unified_20261130 as combined
import content_pipeline as p
OUT=ROOT/'data/avito_unified_live_readback_20261130.json'
TARGET=combined.FEED_ID
AD_ID=8608623767
EXPECTED_TITLE='Мехатроник DQ200 0AM927769D/E/F/G/K ТЕСТ НА АВТО'
def safe_error(e): return {'type':type(e).__name__}
def run():
    j={'checked_at_utc':datetime.now(timezone.utc).isoformat(),
       'mode':'strict_read_only','target_feed_id':TARGET,'expected_avito_id':AD_ID,
       'seller_mutations':0}
    try:
        profile=base.profile()
        j['registered_tools_feed']=any(f.get('feed_url')==base.URL for f in profile['feeds_data'])
        from scripts.apply_dq200_prices_20261120 import gh
        release=gh('GET','/releases/tags/product-photos').json()
        stable=base.release_asset(release,'avito_tools_feed.xml')
        raw=base.exact_asset_bytes(stable)
        _, ads=base.original_ads(raw)
        newad=ET.fromstring(ads[TARGET])
        j['source']={
          'title':newad.findtext('Title'),'price':newad.findtext('Price'),
          'image_count':len(newad.findall('Images/Image')),
          'watermarked_all':all('wm-' in x.get('url','') or 'number-D-' in x.get('url','') for x in newad.findall('Images/Image')),
          'title_exact':newad.findtext('Title')==EXPECTED_TITLE,
          'price_exact':newad.findtext('Price')=='58500',
          'all_five_codes_in_large_number_gallery':all(
              any((('number-'+v+'-') if v=='D' else '0AM927769'+v+'_2-wm-') in e.get('url','')
                  for e in newad.findall('Images/Image')) for v in 'DEFGK'),
          'image_urls':[e.get('url') for e in newad.findall('Images/Image')]}
        j['source']['only_number_of_photos']=j['source']['image_count'] == 10
    except Exception as e:
        j['source_error']=safe_error(e)
    try:
        all_items=base.listing_snapshot()
        item=all_items.get(AD_ID)
        j['live_item']={key:item.get(key) for key in ('id','title','price','status','url')} if item else None
        j['live_title_exact']=bool(item and item.get('title')==EXPECTED_TITLE)
        j['live_price_exact']=bool(item and int(item.get('price') or 0)==58500)
        j['live_active']=bool(item and item.get('status')=='active')
    except Exception as e:
        j['live_error']=safe_error(e)
    try:
        mapping=base.autoload_read('/autoload/v2/items/avito_ids',params={'query':TARGET})
        j['binding']=[{'ad_id':row.get('ad_id'),'avito_id':row.get('avito_id')}
                      for row in mapping.get('items',[]) if row.get('ad_id')==TARGET]
        j['binding_exact']=any(str(z['avito_id'])==str(AD_ID) for z in j['binding'])
    except Exception as e:
        j['binding_error']=safe_error(e)
    j['autoload_reports']=[]
    for kind in ('current','last_successful'):
        part={'kind':kind}
        try:
            report,rows=base.report_items(kind)
            part['status']=report.get('status')
            part['upload_id']=report.get('upload_id')
            part['matches']=[{key:row.get(key) for key in ('ad_id','avito_id','avito_status','section','messages','status')}
                             for row in rows if str(row.get('ad_id'))==TARGET]
        except Exception as e:
            part['error']=safe_error(e)
        j['autoload_reports'].append(part)
    j['live_gallery_verification']='Unavailable from listing-summary endpoint; feed images alone do not prove Avito processed all images.'
    j['fully_verified']=bool(j.get('registered_tools_feed') and j.get('source',{}).get('title_exact') and
                              j.get('source',{}).get('price_exact') and j.get('source',{}).get('only_number_of_photos') and
                              j.get('source',{}).get('all_five_codes_in_large_number_gallery') and
                              j.get('live_title_exact') and j.get('live_price_exact') and
                              j.get('live_active') and j.get('binding_exact'))
    OUT.write_text(json.dumps(j,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    p.checkpoint([OUT],live=True)
    print(json.dumps({k:v for k,v in j.items() if k not in ('source','autoload_reports')},ensure_ascii=False))
if __name__=='__main__': run()
