"""Guarded update of exactly one Avito combined DQ200 mechatronics listing.

Only Title and Images change. Title is within conservative 50-char limit.
Five preexisting mech photos + five original OEM number slides (D/E/F/G/K).
Four existing number slides are already verified lossless watermarked assets.
The D slide receives only a transparent LEOPARTS АКПП watermark, no crop,
resizing, retouching or changes outside watermark strokes.
Never change prices, descriptions, other ad elements, other ads, fees or account.
"""
from __future__ import annotations
import io, json, os, sys, re
from pathlib import Path
from xml.etree import ElementTree as ET
from PIL import Image, ImageDraw, ImageFont, ImageChops

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as base
from scripts import avito_mechatronics_unified_20261130 as combined
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as p
from avito_client import list_all_items

TARGET=combined.FEED_ID
OLD_TITLE='Мехатроник DSG7 DQ200 с платой D/E/F/G/K'
TITLE='Мехатроник DQ200 0AM927769D/E/F/G/K ТЕСТ НА АВТО'
DRAFT=combined.DRAFT
OUT=ROOT/'data/avito_unified_board_numbers_title_20261130_result.json'
STAGE=ROOT/'data/avito_unified_board_numbers_title_20261130.xml'
BACKUP=ROOT/'data/avito_unified_board_numbers_title_20261130_before.xml'
ASSET='avito_tools_feed.xml'
FONT='/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf'
REVISIONS='DEFGK'
J={}

def require(ok,message):
    if not ok: raise ValueError(message)

def save(*paths):
    J['updated_utc']=p.stamp()
    p.write_json(OUT,J)
    p.checkpoint([OUT,*paths],live=True)
    print('AVITO_UNIFIED_BOARD_NUMBERS_TITLE',J.get('status'),flush=True)

def locate(raw):
    _,ads=base.original_ads(raw)
    require(TARGET in ads,'Combined Avito Ad is missing')
    blob=ads[TARGET]
    ad=ET.fromstring(blob)
    require(ad.findtext('Id')==TARGET and ad.find('AvitoId') is None,
            'Target ad binding mismatch')
    return ad,blob,ads

def protected_blob(blob):
    patterns=[rb'<Title(?:\s[^>]*)?>.*?</Title>',
              rb'<Images(?:\s[^>]*)?>.*?</Images>']
    for pattern in patterns:
        blob,n=re.subn(pattern,b'<CHANGED_FIELD/>',blob,count=1,flags=re.S)
        require(n==1,'Missing/duplicate allowed field')
    return blob

def current_draft():
    d=json.loads(DRAFT.read_text(encoding='utf-8'))
    require(d['draft_id']==TARGET and d['title']==OLD_TITLE and
            d['price_rub']==58500 and
            [x['revision'] for x in d['variants']]==list(REVISIONS) and
            [x['price_rub'] for x in d['variants']]==[58500,62500,62500,62500,62500] and
            len(d['gallery'])==7 and
            [x['variant'] for x in d['gallery'][:5]]==list(REVISIONS),
            'Owner-approved original title, prices or gallery have changed')
    require(len(TITLE)==48,'Exact safe owner title changed')
    return d

def existing_oem_slides():
    result=json.loads((ROOT/'data/avito_boards_listing_20261127_result.json').read_text())
    manifest=json.loads((ROOT/'data/avito_boards_original_photos_20261127_expected.json').read_text())
    urls=result['gallery_urls']; expected=manifest['gallery']
    require(len(urls)==len(expected)==18,'Expected verified existing board gallery not found')
    result={}
    for letter,position in [('E',8),('F',11),('G',14),('K',17)]:
        url=urls[position-1]
        record=expected[position-1]
        require(record['position']==position and record['sha256'][:10] in url and
                '0AM927769'+letter+'_2-wm-' in url,
                'Missing audited large OEM number slide for '+letter)
        raw=base.public_bytes(url)
        require(base.sha(raw)==record['sha256'],'Referenced watermark image bytes changed')
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            require(im.format=='PNG' and list(im.size)==record['dimensions'],
                    'Existing board slide size/format mismatch')
        result[letter]=url
    return result

def d_mark(original):
    with Image.open(io.BytesIO(original)) as im:
        im.load()
        require(im.format=='PNG' and getattr(im,'n_frames',1)==1 and
                im.getexif().get(274,1)==1,'Unexpected D large-number original format')
        rgb=im.convert('RGB')
        alpha=(im.convert('RGBA').getchannel('A')
                if 'A' in im.mode or 'transparency' in im.info else None)
        icc=im.info.get('icc_profile')
    w,h=rgb.size
    font=ImageFont.truetype(FONT,max(12,round(38*min(w,h)/960)))
    word='LEOPARTS АКПП'
    b=font.getbbox(word)
    stamp=Image.new('L',(b[2]-b[0]+12,b[3]-b[1]+12),0)
    ImageDraw.Draw(stamp).text((6-b[0],6-b[1]),word,font=font,fill=74)
    stamp=stamp.rotate(24,resample=Image.Resampling.BICUBIC,expand=True)
    require(stamp.width<w and stamp.height<h,'Watermark exceeds image')
    mask=Image.new('L',(w,h),0)
    stencil=stamp.point(lambda v:255 if v else 0)
    # Watermarks are on top/bottom margins and do not alter the OEM text layout.
    for fx,fy in [(0.25,.16),(.25,.84),(.77,.85)]:
        x=max(0,min(w-stamp.width,round(fx*w-stamp.width/2)))
        y=max(0,min(h-stamp.height,round(fy*h-stamp.height/2)))
        mask.paste(stamp,(x,y),stencil)
    output=Image.composite(Image.new('RGB',rgb.size,'white'),rgb,mask)
    if alpha is not None: output.putalpha(alpha)
    buf=io.BytesIO()
    output.save(buf,format='PNG',**({'icc_profile':icc} if icc else {}))
    data=buf.getvalue()
    with Image.open(io.BytesIO(data)) as check:
        check.load()
        require(check.format=='PNG' and check.size==rgb.size,
                'D zoom changed dimensions')
        diff=ImageChops.difference(check.convert('RGB'),rgb)
        outside=mask.point(lambda x:0 if x else 255)
        require(ImageChops.multiply(diff,Image.merge('RGB',[outside]*3)).getbbox() is None
                and diff.getbbox() is not None,
                'D zoom changed pixels outside watermark or watermark invisible')
        require(check.info.get('icc_profile')==icc,'D color profile changed')
        if alpha is not None:
            require(ImageChops.difference(check.getchannel('A'),alpha).getbbox() is None,
                    'D alpha channel changed')
    return data,{'sha_before':base.sha(original),'sha_after':base.sha(data),
                 'dimensions':[w,h],'pixels_outside_watermark_unchanged':True,
                 'no_resize_or_crop':True,'watermark':'LEOPARTS АКПП'}

def number_urls(release):
    src=json.loads((ROOT/'data/photo_upload_cache.json').read_text())['0AM927769D_2.png']['url']
    require(src.startswith(base.BASE) and '/0AM927769D_2.png' in src,
            'D large OEM number source mismatch')
    data=base.public_bytes(src)
    wm,audit=d_mark(data)
    name='avito-unified-dq200-number-D-'+base.sha(wm)[:16]+'.png'
    base.upload_asset(release,name,wm,'image/png')
    urls=existing_oem_slides()
    urls['D']=base.BASE+name
    return urls,audit

def edit_one(raw,d,number_photos):
    ad,blob,ads=locate(raw)
    require(ad.findtext('Title')==OLD_TITLE and
            ad.findtext('Description')==d['description'] and
            ad.findtext('Price')=='58500' and
            ad.findtext('OEM')==d['oem_field'] and
            ad.findtext('ListingFee')=='Package' and
            ad.findtext('AdStatus')=='Free',
            'Protected commercial fields/title differ from expected')
    old_urls=[x.get('url') for x in ad.findall('Images/Image')]
    require(old_urls==[x['url'] for x in d['gallery']],
            'Existing seven original watermarked photos differ')
    require(len(old_urls)==7 and len(number_photos)==5,
            'Unexpected source gallery count')
    # Avito max 10: preserve first five existing mechatronic images, append
    # all five OEM number close-ups. Existing final two images remain in
    # repository and their original files are never edited or deleted.
    new_urls=old_urls[:1]+[number_photos[x] for x in REVISIONS]+old_urls[1:5]
    require(len(new_urls)==10 and len(set(new_urls))==10,
            'New gallery must contain exactly 10 distinct slides')
    new_title=ET.Element('Title');new_title.text=TITLE
    imgs=ET.Element('Images')
    for url in new_urls:ET.SubElement(imgs,'Image',{'url':url})
    title_raw=re.search(rb'<Title(?:\s[^>]*)?>.*?</Title>',blob,re.S)
    images_raw=re.search(rb'<Images(?:\s[^>]*)?>.*?</Images>',blob,re.S)
    require(title_raw is not None and images_raw is not None,
            'Cannot safely target two fields')
    newblob=blob.replace(title_raw.group(),ET.tostring(new_title,encoding='utf-8'),1)
    newblob=newblob.replace(images_raw.group(),ET.tostring(imgs,encoding='utf-8'),1)
    require(protected_blob(newblob)==protected_blob(blob),'Unexpected changed field in target')
    updated=raw.replace(blob,newblob,1)
    ad_after,blob_after,ads_after=locate(updated)
    require(blob_after==newblob and
            all(ads_after[k]==v for k,v in ads.items() if k!=TARGET),
            'Some other Ad bytes changed')
    require(ad_after.findtext('Title')==TITLE and
            [z.get('url') for z in ad_after.findall('Images/Image')]==new_urls and
            ad_after.findtext('Price')=='58500','Updated fields mismatch')
    return updated,new_urls,old_urls

def main():
    global J
    require(os.getenv('GITHUB_REF')=='refs/heads/main','Main branch only')
    p.current_main()
    d=current_draft()
    J=json.loads(OUT.read_text()) if OUT.exists() else {
        'feed_id':TARGET,'owner_requested':True,'seller_writes':0,'forced_imports':0,
        'status':'prepared','created_utc':p.stamp()}
    require(J['feed_id']==TARGET and not J.get('publication_intent'),
            'Existing unresolved publication intent')
    try:
        profile=base.profile()
        require(sum(x.get('feed_url')==base.URL for x in profile['feeds_data'])==1,
                'Registered combined source feed is unavailable')
        profile_hash=base.account_config_fingerprint(profile)
        release=gh('GET','/releases/tags/product-photos').json()
        origasset=base.release_asset(release,ASSET)
        original=base.exact_asset_bytes(origasset)
        otherhash={r['feed_url']:base.sha(base.public_bytes(r['feed_url']))
                   for r in profile['feeds_data'] if r['feed_url'] != base.URL}
        mapping=base.autoload_read('/autoload/v2/items/avito_ids',params={'query':TARGET})
        found=[x for x in mapping.get('items',[]) if str(x.get('ad_id'))==TARGET]
        require(len(found)<=1 and
                all(str(x.get('avito_id') or '') in ('','None','8608623767') for x in found),
                'Combined listing is linked to an unexpected Avito ID')
        pictures,audit=number_urls(release)
        updated,urls,before_urls=edit_one(original,d,pictures)
        STAGE.write_bytes(updated)
        BACKUP.write_bytes(original)
        J.update(status='validated_not_published',
                 before_sha=base.sha(original),after_sha=base.sha(updated),
                 original_asset_id=origasset['id'],
                 owner_title=TITLE,owner_title_chars=len(TITLE),
                 new_gallery_urls=urls,before_gallery_urls=before_urls,
                 first_photo_unchanged=True,
                 original_first_five_unchanged=True,
                 original_last_two_preserved_in_source_archive=True,
                 board_versions_all_included=list(REVISIONS),
                 D_watermark_audit=audit,
                 other_ads_byte_identical=True,protected_profile_hash=profile_hash,
                 other_feed_hashes=otherhash)
        save(STAGE,BACKUP)
        name='avito_tools_feed.numbers-title-20261130-'+base.sha(updated)[:16]+'.xml'
        backupname='avito_tools_feed.before-numbers-title-20261130-'+str(origasset['id'])+'.xml'
        base.upload_asset(release,name,updated,'application/xml')
        staged=base.release_asset(release,name)
        again=gh('GET','/releases/tags/product-photos').json()
        live_asset=base.release_asset(again,ASSET)
        require(live_asset['id']==origasset['id'] and
                base.exact_asset_bytes(live_asset)==original and
                base.account_config_fingerprint(base.profile())==profile_hash,
                'Feed or seller profile changed concurrently')
        require(not any(x.get('name')==backupname for x in again['assets']),
                'Backup name collision')
        require(all(base.sha(base.public_bytes(u))==digest
                    for u,digest in otherhash.items()),
                'Other registered feed differs')
        J.update(status='publication_intent',publication_intent=True,
                 staged_asset_id=staged['id'],backup_name=backupname)
        save()
        p.current_main()
        rename_asset(origasset['id'],backupname)
        try:rename_asset(staged['id'],ASSET)
        except Exception:
            newer=gh('GET','/releases/tags/product-photos').json()
            if not any(x.get('name')==ASSET for x in newer['assets']):
                rename_asset(origasset['id'],ASSET)
            raise
        newest=base.release_asset(gh('GET','/releases/tags/product-photos').json(),ASSET)
        require(newest['id']==staged['id'] and
                base.exact_asset_bytes(newest)==updated,
                'Published XML differs from new target')
        require(base.account_config_fingerprint(base.profile())==profile_hash and
                all(base.sha(base.public_bytes(u))==digest for u,digest in otherhash.items()),
                'After publication, another feed/profile differs')
        fresh=json.loads(DRAFT.read_text(encoding='utf-8'))
        require(fresh==d,'Draft changed concurrently')
        fresh['title']=TITLE
        new_gallery=[]
        for idx,u in enumerate(urls):
            if u in [x['url'] for x in d['gallery']]:
                src=next(x for x in d['gallery'] if x['url']==u)
                new_gallery.append(src)
            else:
                letter=next(letter for letter in REVISIONS if pictures[letter]==u)
                new_gallery.append({'variant':'номер платы '+letter,'url':u})
        fresh['gallery']=new_gallery
        fresh['gallery_policy']='Only title and images updated; five large OEM number slides D/E/F/G/K; original sources preserved'
        fresh['publication']['title_gallery_patch']=str(OUT.relative_to(ROOT))
        p.write_json(DRAFT,fresh)
        J.update(status='published_pending_avito_processing',
                 target_asset_id=newest['id'],public_feed_verified=True,
                 protected_fields_byte_identical=True,other_ads_byte_identical=True,
                 other_feeds_unchanged=True,profile_unchanged=True,
                 seller_writes=0,forced_imports=0)
        J.pop('error',None);J.pop('error_type',None)
        save(DRAFT)
        return 0
    except Exception as exc:
        J['status']='blocked_or_unverified'
        J['error_type']=type(exc).__name__
        if isinstance(exc,ValueError):J['error']=str(exc)[:400]
        save()
        return 1

if __name__=='__main__':
    sys.exit(main())
