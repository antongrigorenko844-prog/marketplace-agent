"""Owner-requested regional MANUAL MINIMUM bids for only two DQ200 Avito ads.

Data extracted from provided 2026-11-30 Avito price-list.xlsx, source SHA
preserved. 173 named locations, 1 pseudo-region "другой регион" left at
native fallback minimum, not sent as a nonexistent Avito geography.

Does not change prices, images, title, description, XL, search x2, billing,
existing other ads, other registered feeds, or profile. No budget invented.
No external purchase. Idempotent/intent-guarded stable XML asset swap.
"""
import json, zlib,base64,os,sys
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import avito_client as av
import content_pipeline as cp

TWO={
  'leoparts-avito-mechatronics-dq200-all-boards-20261130-01':{
    'id':8608623767,'category_state':'Б/у','key':'used',
    'price':'58500','title':'Мехатроник DQ200 0AM927769D/E/F/G/K ТЕСТ НА АВТО',
    'moscow_penny':1100},
  'leoparts-avito-electronic-boards-20261127-01':{
    'id':8580863654,'category_state':'Новое','key':'new',
    'price':'36500','title':'Электронная плата мехатроника DQ200 DSG7 0AM927769D/E/F/G/K',
    'moscow_penny':690}
}
SOURCE=ROOT/'data/avito_two_dq200_regional_minima_20261130.json'
OUT=ROOT/'data/avito_two_dq200_manual_minima_20261130_result.json'
ASSET='avito_tools_feed.xml'
STAGED=ROOT/'data/avito_two_dq200_manual_minima_20261130.xml'
BACKUP=ROOT/'data/avito_two_dq200_manual_minima_20261130_before.xml'
J={}
def check(ok,msg):
    if not ok:raise ValueError(msg)
def save(*files):
    J['updated_utc']=cp.stamp()
    cp.write_json(OUT,J)
    cp.checkpoint([OUT,*files],live=True)
    print('AVITO_MANUAL_MINIMUMS',J.get('status'),flush=True)
def rates():
    d=json.loads(SOURCE.read_text(encoding='utf-8'))
    check(d['file_sha256']=='6c42d21d8dc31b5ec5ba6ea11be91b1de0b0c39612e26951193b8b9ed84fb5ed'
          and d['region_count']==174 and d['used_excel_row']==2789 and d['new_excel_row']==2806,
          'User supplied price list identity changed')
    obj=json.loads(zlib.decompress(base64.b64decode(d['data'])).decode())
    entries=obj['r']
    check(len(entries)==174 and len({x[0] for x in entries})==174,
          'Regional bids have missing/repeated locations')
    check(all(type(x[1])==type(x[2])==int and 0<x[1]<=1100 and
              0<x[2]<=690 for x in entries),'Values outside source range')
    check(any(x[0]=='Москва' and x[1]==1100 and x[2]==690 for x in entries),
          'Moscow minima do not match official source')
    check(any(x[0]=='другой регион' and x[1]==600 and x[2]==360
              for x in entries),'Fallback tariff invalid')
    return entries
def verify_live():
    # Read-only guarantee we're patching the exact established ads, never
    # another seller's listing and no overwriting a different manual bid.
    read=b.autoload_read('/autoload/v2/items/avito_ids',
           params={'query':'leoparts-avito-mechatronics-dq200-all-boards-20261130-01'})
    check(any(str(x.get('avito_id'))=='8608623767'
              for x in read.get('items',[])
              if x.get('ad_id') in TWO),'Mechatronic binding differs')
    read2=b.autoload_read('/autoload/v2/items/avito_ids',
            params={'query':'leoparts-avito-electronic-boards-20261127-01'})
    check(any(str(x.get('avito_id'))=='8580863654'
              for x in read2.get('items',[])
              if x.get('ad_id') in TWO),'Board binding differs')
    for fid,d in TWO.items():
        result=av._request('GET',f'/cpxpromo/1/getBids/{d["id"]}',retries=2)
        check(result.get('actionTypeID')==5 and
              result.get('manual',{}).get('minBidPenny')==d['moscow_penny'],
              'Live min bid does not agree with user file for '+fid)
        # Existing XL comes from paid API and is deliberately not edited in XML.
    return True
def make(source,entries):
    _,ads=b.original_ads(source)
    check(set(TWO).issubset(set(ads)),'One approved ad is missing')
    updated=source
    count=0
    for feed_id,d in TWO.items():
        old=ads[feed_id]
        ad=ET.fromstring(old)
        check(ad.findtext('Price')==d['price'] and
              ad.findtext('Title')==d['title'] and
              ad.findtext('Condition')==d['category_state'] and
              ad.findtext('ListingFee')=='Package' and
              ad.findtext('AdStatus')=='Free' and
              ad.findtext('PromoBidcorrectionsPlacement')=='2',
              'Original card critical fields changed: '+feed_id)
        check(ad.find('Promo') is None and ad.find('PromoManualOptions') is None and
              ad.find('PromoAutoOptions') is None,
              'Existing custom promo detected: do not override')
        promo=ET.Element('Promo');promo.text='Manual'
        opts=ET.Element('PromoManualOptions')
        for name,used,new in entries:
            if name=='другой регион':
                continue # Keep Avito native fallback minimum, not a real location
            value=used if d['key']=='used' else new
            item=ET.SubElement(opts,'Item')
            ET.SubElement(item,'Region').text=name
            ET.SubElement(item,'Bid').text=str(value)
        check(len(opts)==173 and
              [x.findtext('Region') for x in opts].count('Москва')==1 and
              [x.findtext('Bid') for x in opts if x.findtext('Region')=='Москва']==[str(d['moscow_penny'])],
              'Regional manual bid XML incomplete')
        add=ET.tostring(promo,encoding='utf-8')+ET.tostring(opts,encoding='utf-8')
        check(old.endswith(b'</Ad>') and old.count(b'</Ad>')==1,
              'Unexpected target boundary')
        newer=old[:-5]+add+b'</Ad>'
        check(newer.replace(add,b'')==old,'One target has non-promo changes')
        updated=updated.replace(old,newer,1)
        count+=len(opts)
    _,new_ads=b.original_ads(updated)
    check(len(new_ads)==len(ads) and set(new_ads)==set(ads),
          'XML ad count changed')
    check(all(new_ads[k]==v for k,v in ads.items() if k not in TWO),
          'Unrelated ad modified')
    for fid,d in TWO.items():
        old,new=ads[fid],new_ads[fid]
        ad=ET.fromstring(new)
        extra=ad.find('PromoManualOptions')
        check(extra is not None and ad.findtext('Promo')=='Manual' and
              len(extra.findall('Item'))==173 and
              ad.findtext('PromoBidcorrectionsPlacement')=='2',
              'Patched promo fields incomplete')
        remove=ET.tostring(ad.find('Promo'),encoding='utf-8')+ET.tostring(extra,encoding='utf-8')
        check(new.replace(remove,b'')==old,'Protected fields modified')
    check(count==346,'Both ads need 173 bid rows')
    return updated
def main():
    global J
    check(os.getenv('GITHUB_REF')=='refs/heads/main','Main only')
    cp.current_main()
    J=(json.loads(OUT.read_text()) if OUT.exists() else {
        'status':'initial','targets':[x['id'] for x in TWO.values()],
        'owner_requested':True,'seller_api_writes':0,'paid_vas_purchases':0,
        'other_ads_modified':0,'manual_daily_limit':None})
    check(J['targets']==[x['id'] for x in TWO.values()] and
          not J.get('publication_intent'),'Scope differs/uncertain earlier attempt')
    try:
        entries=rates()
        verify_live()
        profile=b.profile()
        check(sum(x.get('feed_url')==b.URL for x in profile['feeds_data'])==1,
              'Registered source unavailable')
        fp=b.account_config_fingerprint(profile)
        release=gh('GET','/releases/tags/product-photos').json()
        before_asset=b.release_asset(release,ASSET)
        original=b.exact_asset_bytes(before_asset)
        new=make(original,entries)
        other={x['feed_url']:b.sha(b.public_bytes(x['feed_url']))
               for x in profile['feeds_data'] if x['feed_url']!=b.URL}
        STAGED.write_bytes(new);BACKUP.write_bytes(original)
        J.update(status='validated_not_published',
            source_price_file_sha256='6c42d21d8dc31b5ec5ba6ea11be91b1de0b0c39612e26951193b8b9ed84fb5ed',
            regions_in_price_list=174,manual_bid_regions_per_listing=173,
            other_region_fallback='native Avito minimum',
            bids_in_kopecks=True, search_x2_preserved=True,
            xl_purchased_separately_unchanged=True, paid_vas_purchases=0,
            old_asset_id=before_asset['id'],before_sha=b.sha(original),after_sha=b.sha(new),
            other_ads_byte_identical=True,account_fp=fp,other_feeds_sha=other)
        save(STAGED,BACKUP)
        stagedname='avito_tools_feed.manual_173_min_20261130_'+b.sha(new)[:16]+'.xml'
        backupname='avito_tools_feed.before_manual_173_min_20261130_'+str(before_asset['id'])+'.xml'
        b.upload_asset(release,stagedname,new,'application/xml')
        staged=b.release_asset(release,stagedname)
        fresh=gh('GET','/releases/tags/product-photos').json()
        old=b.release_asset(fresh,ASSET)
        check(old['id']==before_asset['id'] and b.exact_asset_bytes(old)==original and
              not any(a.get('name')==backupname for a in fresh['assets']),
              'Stable asset changed/backup collision')
        check(b.account_config_fingerprint(b.profile())==fp and
              all(b.sha(b.public_bytes(k))==h for k,h in other.items()),
              'Seller profile/other feed changed')
        J.update(status='publication_intent',publication_intent=True,
                 staged_asset_id=staged['id'],backup_name=backupname)
        save()
        cp.current_main()
        rename_asset(before_asset['id'],backupname)
        try:rename_asset(staged['id'],ASSET)
        except Exception:
            current=gh('GET','/releases/tags/product-photos').json()
            if not any(a.get('name')==ASSET for a in current['assets']):
                rename_asset(before_asset['id'],ASSET)
            raise
        finished=b.release_asset(gh('GET','/releases/tags/product-photos').json(),ASSET)
        check(finished['id']==staged['id'] and
              b.exact_asset_bytes(finished)==new,'Public XML failed readback')
        check(b.account_config_fingerprint(b.profile())==fp and
              all(b.sha(b.public_bytes(k))==h for k,h in other.items()),
              'Other feeds or profile modified')
        J.update(status='published_waiting_avito_processing',public_feed_verified=True,
            other_ads_byte_identical=True,other_feeds_unchanged=True,
            account_unchanged=True,output_asset_id=staged['id'])
        J.pop('error',None);J.pop('error_type',None)
        save()
    except Exception as exc:
        J.update(status='blocked_or_unverified',error_type=type(exc).__name__)
        if isinstance(exc,ValueError):J['error']=str(exc)[:420]
        save()
        raise SystemExit(1)
if __name__=='__main__':main()
