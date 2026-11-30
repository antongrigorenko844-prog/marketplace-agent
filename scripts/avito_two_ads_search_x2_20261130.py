"""Update only two Avito ads' search audience multiplier to 2.0.

No manual Bid override: keep native regional tariff minimums unchanged.
No edits to any other ad/price/title/photos, no paid VAS purchase or
other feed/account changes. Owner-approved 2026-11-30.
"""
import json,os,sys
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as p
TARGET={
'leoparts-avito-mechatronics-dq200-all-boards-20261130-01':('58500','Мехатроник DQ200 0AM927769D/E/F/G/K ТЕСТ НА АВТО'),
'leoparts-avito-electronic-boards-20261127-01':('36500','Электронная плата мехатроника DQ200 DSG7 0AM927769D/E/F/G/K')}
OUT=ROOT/'data/avito_two_ads_search_x2_20261130_result.json'
AF='avito_tools_feed.xml'
J={}
def check(flag,msg):
    if not flag:raise ValueError(msg)
def save():
    J['updated_at']=p.stamp()
    p.write_json(OUT,J);p.checkpoint([OUT],live=True)
    print('SEARCH_X2',J.get('status'),flush=True)
def build(src):
    _,ads=b.original_ads(src)
    check(all(k in ads for k in TARGET),'One of two approved ads missing')
    changed=src
    for key,(price,title) in TARGET.items():
        old=ads[key];ad=ET.fromstring(old)
        check(ad.findtext('Price')==price and ad.findtext('Title')==title and
              ad.findtext('ListingFee')=='Package','Target commercial fields changed')
        check(ad.find('Promo') is None and ad.find('PromoManualOptions') is None
              and ad.find('PromoAutoOptions') is None and
              ad.find('PromoBidcorrectionsPlacement') is None,
              'Unrecognized earlier custom promotion')
        check(old.endswith(b'</Ad>'),'Unexpected end of target')
        tag=b'<PromoBidcorrectionsPlacement>2</PromoBidcorrectionsPlacement>'
        new=old[:-5]+tag+b'</Ad>'
        check(new.replace(tag,b'')==old,'Only audience x2 can change')
        changed=changed.replace(old,new,1)
    _,after=b.original_ads(changed)
    check(set(ads)==set(after) and
          all(ads[k]==v for k,v in after.items() if k not in TARGET),
          'Another ad changed')
    for key in TARGET:
        old=ads[key];new=after[key];tag=b'<PromoBidcorrectionsPlacement>2</PromoBidcorrectionsPlacement>'
        check(new.replace(tag,b'')==old and ET.fromstring(new).findtext('PromoBidcorrectionsPlacement')=='2',
              'Patch mismatch')
    return changed
def main():
    global J
    check(os.getenv('GITHUB_REF')=='refs/heads/main','Main only')
    p.current_main()
    J=json.loads(OUT.read_text()) if OUT.exists() else {
       'target_ads':list(TARGET),'status':'prepared','owner_approved':True,
       'other_ads_writes':0,'paid_services_purchased':0,'price_bid_overrides':0,
       'manual_bid_note':'native Avito tariff minimum per region retained by omitting Manual and PromoManualOptions'}
    check(J.get('target_ads')==list(TARGET),'Scope differs')
    try:
        check(not J.get('publication_intent'),'Previous submission uncertain; no blind retry')
        profile=b.profile()
        check(sum(x.get('feed_url')==b.URL for x in profile['feeds_data'])==1,
              'Registered tools feed missing')
        profile_hash=b.account_config_fingerprint(profile)
        release=gh('GET','/releases/tags/product-photos').json()
        old=b.release_asset(release,AF);original=b.exact_asset_bytes(old)
        changed=build(original)
        others={f['feed_url']:b.sha(b.public_bytes(f['feed_url']))
                for f in profile['feeds_data'] if f['feed_url']!=b.URL}
        J.update(status='validated_not_published',before_sha=b.sha(original),
                 after_sha=b.sha(changed),old_id=old['id'],
                 other_ads_byte_identical=True,profile_hash=profile_hash,
                 other_feed_hashes=others,search_multiplier=2)
        save()
        name='avito_tools_feed.search_x2_exact2_20261130_'+b.sha(changed)[:16]+'.xml'
        backup='avito_tools_feed.before_search_x2_20261130_'+str(old['id'])+'.xml'
        b.upload_asset(release,name,changed,'application/xml')
        stage=b.release_asset(release,name)
        newest=gh('GET','/releases/tags/product-photos').json()
        active=b.release_asset(newest,AF)
        check(active['id']==old['id'] and b.exact_asset_bytes(active)==original,
              'Source changed concurrently')
        check(not any(x.get('name')==backup for x in newest['assets']),
              'Backup name collision')
        check(b.account_config_fingerprint(b.profile())==profile_hash and
              all(b.sha(b.public_bytes(u))==h for u,h in others.items()),
              'Profile or other feed changed')
        J.update(status='publication_intent',publication_intent=True,staged_asset_id=stage['id'])
        save()
        p.current_main();rename_asset(old['id'],backup)
        try:rename_asset(stage['id'],AF)
        except Exception:
            rel=gh('GET','/releases/tags/product-photos').json()
            if not any(x.get('name')==AF for x in rel['assets']):
                rename_asset(old['id'],AF)
            raise
        final=b.release_asset(gh('GET','/releases/tags/product-photos').json(),AF)
        check(final['id']==stage['id'] and b.exact_asset_bytes(final)==changed,
              'Public XML differs')
        check(b.account_config_fingerprint(b.profile())==profile_hash and
              all(b.sha(b.public_bytes(u))==h for u,h in others.items()),
              'Other feed/profile changed')
        J.update(status='published_pending_avito_processing',public_verified=True,
                 other_ads_byte_identical=True,other_feeds_unchanged=True,
                 profile_unchanged=True,output_asset_id=stage['id'])
        J.pop('error',None);J.pop('error_type',None)
        save()
    except Exception as e:
        J.update(status='blocked_or_unverified',error_type=type(e).__name__)
        if isinstance(e,ValueError):J['error']=str(e)[:300]
        save()
        raise SystemExit(1)
if __name__=='__main__':main()
