"""Exact requested price and WATERMARK-ONLY update of the NEW combined Avito DQ200 Ad.

Only the Ad with Id leoparts-avito-mechatronics-dq200-all-boards-20261130-01
may be patched. No other XML Ad bytes, title, type, seller settings, prices
outside this one card, images outside this card, import modes or billing changed.
Seven unchanged source photos -> seven lossless watermark-only PNGs.
"""
from __future__ import annotations
import io
import json
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image, ImageDraw, ImageFont, ImageChops
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from scripts import avito_boards_listing_20261127 as base
from scripts.apply_dq200_prices_20261120 import gh, rename_asset
from scripts.avito_mechatronics_unified_20261130 import FEED_ID, DRAFT
import content_pipeline as p

require, sha, canonical = base.require, base.sha, base.canonical
FILENAME = 'avito_tools_feed.xml'
JOURNAL = ROOT / 'data/avito_mechatronics_price_watermarks_20261130_result.json'
ORIGINAL_PRICE = 64500
NEW_PRICE = 58500
OLD_HIGH = 68500
NEW_HIGH = 62500
PHRASE = 'LEOPARTS АКПП'
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf'
COLORS = ((255,255,255),(0,0,0))
STAGE = ROOT / 'data/avito_mechatronics_price_watermarks_20261130.xml'
BEFORE = ROOT / 'data/avito_mechatronics_price_watermarks_20261130_before.xml'
J = {}

def save(*files):
    J['updated_utc'] = p.stamp()
    p.write_json(JOURNAL, J)
    p.checkpoint([JOURNAL, *files], live=True)
    print('AVITO_UNIFIED_PRICE_WM',J.get('status'),flush=True)

def original_draft():
    d = json.loads(DRAFT.read_text(encoding='utf-8'))
    require(d['draft_id'] == FEED_ID and len(d['gallery']) == 7 and
            [x['variant'] for x in d['gallery'][:5]] == list('DEFGK'),
            'New combined listing identity or gallery changed')
    variants = d['variants']
    require([x['revision'] for x in variants] == list('DEFGK'),
            'New combined revision list differs')
    return d

def expected_description(original):
    require(original.count('64 500 ₽')==2 and original.count('68 500 ₽')==4,
            'Expected exact old prices not found in description')
    new = original.replace('64 500 ₽','58 500 ₽').replace('68 500 ₽','62 500 ₽')
    require(new.count('58 500 ₽')==2 and new.count('62 500 ₽')==4,
            'Unexpected new price text count')
    return new

def _get_asset(name):
    return base.release_asset(gh('GET','/releases/tags/product-photos').json(),name)

def watermark_only(source_bytes, index):
    with Image.open(io.BytesIO(source_bytes)) as im:
        im.load()
        require(getattr(im,'n_frames',1) == 1,'Only one static image allowed')
        require(im.getexif().get(274,1) == 1,'Source has unusual EXIF orientation')
        rgb = im.convert('RGB')
        alpha = im.convert('RGBA').getchannel('A') if 'A' in im.mode or 'transparency' in im.info else None
        icc = im.info.get('icc_profile')
    w,h = rgb.size
    font = ImageFont.truetype(FONT,max(12,round(36*min(w,h)/960)))
    bbox = font.getbbox(PHRASE)
    stamp = Image.new('L',(bbox[2]-bbox[0]+12,bbox[3]-bbox[1]+12),0)
    ImageDraw.Draw(stamp).text((6-bbox[0],6-bbox[1]), PHRASE, font=font,fill=74)
    stamp = stamp.rotate(24, resample=Image.Resampling.BICUBIC, expand=True)
    require(stamp.width < w and stamp.height < h,
            'Photo too small to safely add watermark')
    mask=Image.new('L',(w,h),0)
    stencil=stamp.point(lambda v:255 if v>0 else 0)
    centers=[(.56,.27),(.27,.60),(.75,.74)]
    for fx,fy in centers:
        x=max(0,min(w-stamp.width,round(fx*w-stamp.width/2)))
        y=max(0,min(h-stamp.height,round(fy*h-stamp.height/2)))
        mask.paste(stamp,(x,y),stencil)
    output = Image.composite(Image.new('RGB',rgb.size,'white'),rgb,mask)
    if alpha is not None:
        output.putalpha(alpha)
    kw={'icc_profile':icc} if icc else {}
    buf=io.BytesIO(); output.save(buf,format='PNG',**kw)
    raw=buf.getvalue()
    with Image.open(io.BytesIO(raw)) as v:
        v.load()
        require(v.size==(w,h) and v.format=='PNG','Image resized or changed format unexpectedly')
        diff=ImageChops.difference(v.convert('RGB'),rgb)
        outside=mask.point(lambda x:0 if x else 255)
        no_area_changes=ImageChops.multiply(diff,Image.merge('RGB',[outside]*3)).getbbox() is None
        require(no_area_changes,'Pixels outside watermark changed')
        require(diff.getbbox() is not None,'Invisible watermark')
        require(ImageChops.difference(v.convert('RGB'),output.convert('RGB')).getbbox() is None,
                'PNG did not roundtrip losslessly')
        require(v.info.get('icc_profile')==icc,'ICC profile changed')
        if alpha is not None:
            require(ImageChops.difference(v.getchannel('A'),alpha).getbbox() is None,
                    'Alpha channel changed')
    return raw, {'source_sha256':sha(source_bytes),'output_sha256':sha(raw),
        'original_dimensions':[w,h], 'watermarked_dimensions':[w,h],
        'pixels_unchanged_outside_watermark':True,'color_profile_preserved':True,
        'alpha_preserved':True,'no_resize_no_crop_no_redraw':True,
        'watermark':PHRASE,'opacity':74/255,'rotation_deg':24,'stamps':3,
        'original_gallery_position':index}

def release_upload(release, filename, body):
    url=base.upload_asset(release,filename,body,'image/png')
    require(base.public_bytes(url)==body,'Watermark upload did not roundtrip')
    return url

def target(raw):
    _, ads = base.original_ads(raw)
    require(FEED_ID in ads, 'Target new combined Ad not found in existing registered feed')
    blob=ads[FEED_ID]
    elem=ET.fromstring(blob)
    require(elem.findtext('Id') == FEED_ID and elem.find('AvitoId') is None,
            'Target binding is not isolated')
    require(elem.findtext('ListingFee')=='Package' and elem.findtext('AdStatus')=='Free',
            'Do not change payment/advertising settings')
    return elem, blob, ads

def changed_only_fields(old_blob,new_blob):
    def blank(blob):
        for name in ('Description','Price','Images'):
            pattern = (rb'<'+name.encode()+rb'(?:\s[^>]*)?>.*?</'+name.encode()+rb'>')
            replaced,count = re.subn(pattern,b'<'+name.encode()+b'/>',blob, count=1, flags=re.S)
            require(count==1,'Missing or duplicate mutable target field '+name)
            blob=replaced
        return blob
    require(blank(old_blob)==blank(new_blob),'A forbidden field in target card changed')

def make_updated_feed(raw, d, new_urls):
    old_ad, old_blob, others = target(raw)
    desc = old_ad.findtext('Description')
    require(old_ad.findtext('Title')==d['title'] and
            int(old_ad.findtext('Price')) == ORIGINAL_PRICE and
            old_ad.findtext('OEM')==d['oem_field'] and
            desc==d['description'],
            'Live new Ad no longer matches exact approved source')
    old_urls=[x.get('url') for x in old_ad.findall('Images/Image')]
    require(old_urls==[x['url'] for x in d['gallery']],
            'Live original gallery differs; will not replace unknown photos')
    require(len(new_urls)==len(old_urls)==7,'Gallery count/order mismatch')
    expected_desc=expected_description(desc)
    desc_match=re.search(rb'<Description>.*?</Description>',old_blob,flags=re.S)
    price_match=re.search(rb'<Price>.*?</Price>',old_blob,flags=re.S)
    imgs_match=re.search(rb'<Images>.*?</Images>',old_blob,flags=re.S)
    require(all((desc_match,price_match,imgs_match)),'Expected XML field encoding changed')
    desc_xml=ET.tostring(ET.Element('Description'),encoding='utf-8') # guard XML serializer available
    node=ET.Element('Description');node.text=expected_desc
    new_desc=ET.tostring(node,encoding='utf-8')
    new_price=b'<Price>'+str(NEW_PRICE).encode()+b'</Price>'
    imgs=ET.Element('Images')
    for url in new_urls:
        ET.SubElement(imgs,'Image',{'url':url})
    new_imgs=ET.tostring(imgs,encoding='utf-8')
    new_blob=old_blob.replace(desc_match.group(),new_desc,1).replace(
        price_match.group(),new_price,1).replace(imgs_match.group(),new_imgs,1)
    require(new_blob!=old_blob,'No target changes')
    changed_only_fields(old_blob,new_blob)
    new=raw.replace(old_blob,new_blob,1)
    require(new.count(new_blob)==1,'Target is not uniquely replaced')
    after_ad,after_blob,after_ads=target(new)
    require(after_blob==new_blob and all(after_ads[k]==v for k,v in others.items() if k!=FEED_ID),
            'Existing other Ads bytes changed')
    require(after_ad.findtext('Description')==expected_desc and
            after_ad.findtext('Price')==str(NEW_PRICE),'Price/description roundtrip mismatch')
    require([x.get('url') for x in after_ad.findall('Images/Image')]==new_urls,
            'Watermarked gallery URLs reordered')
    return new,expected_desc

def update_draft(d, desc, urls, info):
    fresh=original_draft()
    require(fresh==d,'Draft changed concurrently')
    result=json.loads(json.dumps(d,ensure_ascii=False))
    result['price_rub']=NEW_PRICE
    for x in result['variants']:
        x['price_rub']=NEW_PRICE if x['revision']=='D' else NEW_HIGH
    result['description']=desc
    for x,url in zip(result['gallery'],urls):
        x['url']=url
    result['gallery_policy']='Original seven photos, same sequence/dimensions; only LEOPARTS АКПП watermark overlay'
    result['publication']['price_watermark_patch']='data/avito_mechatronics_price_watermarks_20261130_result.json'
    result['publication']['status']='published_pending_scheduled_avito_processing'
    p.write_json(DRAFT,result)
    return result

def main():
    global J
    require(os.getenv('GITHUB_REF')=='refs/heads/main','main only')
    p.current_main()
    J=json.loads(JOURNAL.read_text(encoding='utf-8')) if JOURNAL.exists() else {
        'feed_id':FEED_ID,'status':'created','created_utc':p.stamp(),
        'other_cards_changed':False, 'paid_promotion':False,
        'forced_import':False,'seller_profile_writes':0}
    require(J['feed_id']==FEED_ID,'Patch journal wrong listing ID')
    try:
        original=original_draft()
        account=base.profile()
        require(sum(f['feed_url']==base.URL for f in account['feeds_data'])==1,
                'Registered tools feed unavailable/ambiguous')
        profile_hash=base.account_config_fingerprint(account)
        release=gh('GET','/releases/tags/product-photos').json()
        current_asset=base.release_asset(release,FILENAME)
        feed=base.exact_asset_bytes(current_asset)
        target_ad,blob,old_ads=target(feed)
        existing_binding=base.autoload_read('/autoload/v2/items/avito_ids', params={'query':FEED_ID})
        matches=[x for x in existing_binding.get('items',[]) if str(x.get('ad_id'))==FEED_ID]
        old_ids={8294158112,8396041349,8347440081,8548835790,8396258649}
        require(len(matches)<=1,'Existing target has multiple bindings')
        require(all(not str(x.get('avito_id') or '').isdigit() or
                    int(x['avito_id']) not in old_ids for x in matches),
                'Target erroneously linked to a protected old Ad')
        if target_ad.findtext('Price')==str(NEW_PRICE):
            # Idempotent readback only, no further changes.
            require(all(t in target_ad.findtext('Description','') for t in
                        ('58 500 ₽','62 500 ₽')),'Price done but description not patched')
            J.update(status='already_published_readback_only',
                     feed_hash_sha256=sha(feed),binding=matches)
            save();return 0
        require(target_ad.findtext('Price')==str(ORIGINAL_PRICE),
                'Unexpected target price; do not overwrite')
        require(not J.get('publication_intent'),
                'Earlier publication intent unresolved; manual readback required')
        other_feeds={f['feed_url']:sha(base.public_bytes(f['feed_url']))
                     for f in account['feeds_data'] if f['feed_url'] != base.URL}
        verified_urls=[];audit=[]
        for idx,x in enumerate(original['gallery'],1):
            raw=base.public_bytes(x['url'])
            wm,info=watermark_only(raw,idx)
            name='avito-dq200-all-20261130-wm-%02d-%s.png'%(idx,sha(wm)[:12])
            url=release_upload(release,name,wm)
            verified_urls.append(url)
            audit.append({'variant':x['variant'],'original':x['url'],'watermarked':url,**info})
        new,desc=make_updated_feed(feed,original,verified_urls)
        STAGE.parent.mkdir(parents=True,exist_ok=True)
        STAGE.write_bytes(new);BEFORE.write_bytes(feed)
        J.update(status='validated_not_published',before_asset_id=current_asset['id'],
                before_feed_sha256=sha(feed),new_feed_sha256=sha(new),
                previous_price_rub=ORIGINAL_PRICE,new_price_rub=NEW_PRICE,
                other_prices_rub=NEW_HIGH,seven_gallery_pictures=len(audit),
                watermark_audit=audit, changed_fields=['Price','Description','Images'],
                other_ads_byte_identical=True, account_hash=profile_hash,
                other_feeds_sha256=other_feeds)
        save(STAGE,BEFORE)
        stage_name='avito_tools_feed.mecha_price_wm_20261130_'+sha(new)[:16]+'.xml'
        backup_name='avito_tools_feed.before_mecha_price_wm_20261130_'+str(current_asset['id'])+'.xml'
        base.upload_asset(release,stage_name,new,'application/xml')
        staged=base.release_asset(release,stage_name)
        J.update(status='staged_not_published',stage_name=stage_name,
                 backup_name=backup_name, staged_asset_id=staged['id'])
        save()
        require(base.account_config_fingerprint(base.profile())==profile_hash,
                'Autoload profile changed during staging')
        latest_release=gh('GET','/releases/tags/product-photos').json()
        newest=base.release_asset(latest_release,FILENAME)
        require(newest['id']==current_asset['id'] and
                base.exact_asset_bytes(newest)==feed,
                'Stable source feed changed concurrently')
        require(not any(a['name']==backup_name for a in latest_release['assets']),
                'Backup name already used')
        require(all(sha(base.public_bytes(u))==h for u,h in other_feeds.items()),
                'Other registered feed changed concurrently')
        J.update(status='publication_intent',publication_intent=True)
        save()
        p.current_main()
        rename_asset(current_asset['id'],backup_name)
        try:
            rename_asset(staged['id'],FILENAME)
        except Exception:
            rel=gh('GET','/releases/tags/product-photos').json()
            if not any(a.get('name')==FILENAME for a in rel['assets']):
                rename_asset(current_asset['id'],FILENAME)
            raise
        published=base.release_asset(gh('GET','/releases/tags/product-photos').json(),FILENAME)
        require(published['id']==staged['id'] and
                base.exact_asset_bytes(published)==new,
                'Published feed not verified')
        _,new_blob,new_ads=target(new)
        changed_only_fields(blob,new_blob)
        require(all(new_ads[k]==v for k,v in old_ads.items() if k!=FEED_ID),
                'Another card was changed')
        require(base.account_config_fingerprint(base.profile())==profile_hash,
                'Seller profile changed')
        require(all(sha(base.public_bytes(u))==h for u,h in other_feeds.items()),
                'Another feed was changed')
        update_draft(original,desc,verified_urls,audit)
        J.update(status='published_pending_avito_processing',
                 publication_verified=True,other_ads_byte_identical=True,
                 other_feeds_unchanged=True,profile_unchanged=True,
                 output_asset_id=staged['id'],new_listing_binding=matches)
        J.pop('error_type',None);J.pop('error',None)
        save(DRAFT)
        return 0
    except Exception as exc:
        J.update(status='blocked_or_unverified',error_type=type(exc).__name__)
        if isinstance(exc,ValueError):
            J['error']=str(exc)[:350]
        save()
        return 1

if __name__=='__main__':
    sys.exit(main())
