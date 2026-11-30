"""Owner exact 62-character title change ONLY for Avito 8608623767.

Replace the Title XML element of one single existing combined DQ200 feed Ad,
preserving all other bytes, prices, images, Promo manual regional bids,
search audience x2 and other ads. No paid promotion changes or forced imports.
"""
import os,sys,json,re
from pathlib import Path
from datetime import datetime,timezone
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT)); os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as base
from scripts.apply_dq200_prices_20261120 import gh, rename_asset
import content_pipeline as pipeline
FEED_ID='leoparts-avito-mechatronics-dq200-all-boards-20261130-01'
AVITO_ID=8608623767
PREVIOUS='Мехатроник DQ200 0AM927769D/E/F/G/K ТЕСТ НА АВТО'
REQUESTED='Мехатроник DQ200 DSG7 с платой 0AM927769D/E/F/G/K ТЕСТ на АВТО'
FEED='avito_tools_feed.xml'
DRAFT=ROOT/'drafts/avito_mechatronics_unified_20261130.json'
OUT=ROOT/'data/avito_exact_title_62_20261130_result.json'
BEFORE=ROOT/'data/avito_exact_title_62_20261130_before.xml'
AFTER=ROOT/'data/avito_exact_title_62_20261130.xml'
J={}
def check(v,msg):
    if not v: raise ValueError(msg)
def save(*extra):
    J['updated_utc']=pipeline.stamp()
    pipeline.write_json(OUT,J)
    pipeline.checkpoint([OUT,*extra],live=True)
    print('AVITO_EXACT_TITLE_62',J['status'],flush=True)
def verify_binding():
    x=base.autoload_read('/autoload/v2/items/avito_ids',params={'query':FEED_ID})
    rows=[r for r in x.get('items',[]) if str(r.get('ad_id'))==FEED_ID]
    check(len(rows)==1 and str(rows[0].get('avito_id'))==str(AVITO_ID),
          'New card is not bound to exact expected Avito item')
    return True
def fields(ad):
    return {'title':ad.findtext('Title'),'price':ad.findtext('Price'),
        'image_count':len(ad.findall('Images/Image')),
        'condition':ad.findtext('Condition'),
        'manual':ad.findtext('Promo'),
        'manual_items':len(ad.findall('PromoManualOptions/Item')),
        'search_multiplier':ad.findtext('PromoBidcorrectionsPlacement'),
        'fee':ad.findtext('ListingFee'),'ad_status':ad.findtext('AdStatus')}
def patch(src):
    _,old_ads=base.original_ads(src)
    check(FEED_ID in old_ads,'Exact combined item missing from tools feed')
    old_blob=old_ads[FEED_ID]
    ad=ET.fromstring(old_blob)
    f=fields(ad)
    check(f['title']==PREVIOUS,'Feed title changed; do not overwrite')
    check(f['price']=='58500' and f['image_count']==10 and
          f['manual']=='Manual' and f['manual_items']==173 and
          f['search_multiplier']=='2' and f['fee']=='Package',
          'Protected prices/images/promotion settings differ')
    pattern=rb'<Title(?:\s[^>]*)?>.*?</Title>'
    match=re.search(pattern,old_blob,re.S)
    check(match is not None and len(list(re.finditer(pattern,old_blob,re.S)))==1,
          'Title XML not unique')
    node=ET.Element('Title');node.text=REQUESTED
    new_tag=ET.tostring(node,encoding='utf-8')
    new_blob=old_blob[:match.start()]+new_tag+old_blob[match.end():]
    check(new_blob.replace(new_tag,b'<Title/>')==
          old_blob[:match.start()]+b'<Title/>'+old_blob[match.end():],
          'Unexpected other changes to target')
    updated=src.replace(old_blob,new_blob,1)
    _,new_ads=base.original_ads(updated)
    check(new_ads[FEED_ID]==new_blob and
          all(new_ads[k]==v for k,v in old_ads.items() if k!=FEED_ID),
          'Other ads changed unexpectedly')
    fresh=ET.fromstring(new_ads[FEED_ID])
    check(fields(fresh)=={**f,'title':REQUESTED},'Non-title data changed')
    check(len(REQUESTED)==62,'Owner-requested text length differs')
    return updated,f
def readback():
    evidence={}
    try:
        snapshot=base.listing_snapshot().get(AVITO_ID)
        evidence['item']={k:snapshot.get(k) for k in ('id','title','price','status','url')} if snapshot else None
        evidence['exact_live_title']=bool(snapshot and snapshot.get('title')==REQUESTED)
    except Exception as exc:
        evidence['item_readback_error_type']=type(exc).__name__
    for kind in ('current','last_successful'):
        e={'kind':kind}
        try:
            report,items=base.report_items(kind)
            e['status']=report.get('status')
            e['upload_id']=report.get('upload_id')
            e['matches']=[{
              'avito_id':r.get('avito_id'),'avito_status':r.get('avito_status'),
              'section':r.get('section'),
              'message_codes':[x.get('code') for x in (r.get('messages') or [])]}
              for r in items if r.get('ad_id')==FEED_ID]
        except Exception as exc:e['error_type']=type(exc).__name__
        evidence[kind]=e
    return evidence
def main():
    global J
    check(os.environ.get('GITHUB_REF')=='refs/heads/main','Main only')
    pipeline.current_main()
    J=json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {
        'created_utc':pipeline.stamp(),'status':'initial','feed_id':FEED_ID,
        'avito_id':AVITO_ID,'owner_title_exact':REQUESTED,
        'expected_char_count':62,'seller_writes':0,'other_ads_writes':0,
        'price_writes':0,'images_writes':0,'promotion_writes':0}
    check(J.get('avito_id')==AVITO_ID and J.get('feed_id')==FEED_ID and
          J.get('owner_title_exact')==REQUESTED,'Operation scope differs')
    try:
        verify_binding()
        p=base.profile()
        check(sum(f.get('feed_url')==base.URL for f in p['feeds_data'])==1,
              'Registered tools feed missing')
        fingerprint=base.account_config_fingerprint(p)
        release=gh('GET','/releases/tags/product-photos').json()
        asset=base.release_asset(release,FEED)
        original=base.exact_asset_bytes(asset)
        _,old_ads=base.original_ads(original)
        current=ET.fromstring(old_ads[FEED_ID])
        if current.findtext('Title')==REQUESTED:
            check(fields(current)['price']=='58500','Price changed')
            J.update(status='exact_requested_title_already_in_feed',feed_verified=True,
                     readback=readback())
            save();return
        check(not J.get('publication_intent'),'Previous publication uncertain; do not retry')
        updated,protected=patch(original)
        otherhash={f['feed_url']:base.sha(base.public_bytes(f['feed_url']))
                  for f in p['feeds_data'] if f['feed_url']!=base.URL}
        BEFORE.write_bytes(original);AFTER.write_bytes(updated)
        J.update(status='validated_title_only_not_published',old_title=PREVIOUS,
          new_title=REQUESTED,protected_before=protected,
          before_sha256=base.sha(original),after_sha256=base.sha(updated),
          other_ads_byte_identical=True,old_asset_id=asset['id'],
          fingerprint=fingerprint,other_feeds=otherhash)
        save(BEFORE,AFTER)
        stagedname='avito_tools_feed.title62_exact_20261130_'+base.sha(updated)[:16]+'.xml'
        backupname='avito_tools_feed.before_title62_exact_20261130_'+str(asset['id'])+'.xml'
        base.upload_asset(release,stagedname,updated,'application/xml')
        staged=base.release_asset(release,stagedname)
        latest=gh('GET','/releases/tags/product-photos').json()
        unchanged=base.release_asset(latest,FEED)
        check(unchanged['id']==asset['id'] and
              base.exact_asset_bytes(unchanged)==original and
              not any(x.get('name')==backupname for x in latest['assets']),
              'Concurrent publication or backup conflict')
        check(base.account_config_fingerprint(base.profile())==fingerprint and
              all(base.sha(base.public_bytes(url))==digest for url,digest in otherhash.items()),
              'Autoload profile or other feed changed')
        J.update(status='publication_intent',publication_intent=True,
                 stage_asset_id=staged['id'],backup_name=backupname)
        save()
        pipeline.current_main()
        rename_asset(asset['id'],backupname)
        try:
            rename_asset(staged['id'],FEED)
        except Exception:
            state=gh('GET','/releases/tags/product-photos').json()
            if not any(x.get('name')==FEED for x in state['assets']):
                rename_asset(asset['id'],FEED)
            raise
        final=base.release_asset(gh('GET','/releases/tags/product-photos').json(),FEED)
        check(final['id']==staged['id'] and
              base.exact_asset_bytes(final)==updated,
              'Public feed bytes are different')
        check(base.account_config_fingerprint(base.profile())==fingerprint and
              all(base.sha(base.public_bytes(url))==digest for url,digest in otherhash.items()),
              'Other feeds/account changed post publication')
        d=json.loads(DRAFT.read_text(encoding='utf-8'))
        check(d.get('title')==PREVIOUS and d.get('price_rub')==58500 and len(d.get('gallery',[]))==10,
              'Draft differs from approved original')
        d['title']=REQUESTED
        d['publication']['exact_title_62_update']='data/avito_exact_title_62_20261130_result.json'
        pipeline.write_json(DRAFT,d)
        J.update(status='exact_62_title_published_feed_pending_avito_processing',
                 public_feed_verified=True,only_title_changed=True,
                 other_ads_byte_identical=True,profile_unchanged=True,
                 other_feeds_unchanged=True,
                 output_asset_id=final['id'],readback=readback())
        J.pop('error_type',None);J.pop('error',None)
        save(DRAFT)
    except Exception as e:
        J.update(status='blocked_or_unverified',error_type=type(e).__name__)
        if isinstance(e,ValueError):J['error']=str(e)[:450]
        save()
        raise SystemExit(1)
if __name__=='__main__':main()
