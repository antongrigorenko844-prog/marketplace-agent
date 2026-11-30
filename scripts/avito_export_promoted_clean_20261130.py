"""Export clean pre-watermark originals of ALL confirmed paid-promoted Avito ads.

READ-ONLY to Avito account, listings, promotion, active feeds, photos. The
only remote write is to NEW uniquely named GitHub Release ZIP asset.
Design deliverable includes images and provenance/checksums, never overwrites
any media asset used by current Avito ads.
"""
from __future__ import annotations
import hashlib, io, json, os, sys, zipfile, time, re
from pathlib import Path
from datetime import datetime,timezone
from xml.etree import ElementTree as ET
from urllib.parse import urlsplit,unquote
import requests
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as board_mod
from scripts.apply_dq200_prices_20261120 import gh
import content_pipeline as cp

INV=ROOT/'data/avito_promoted_all_20261130_inventory.json'
MECH_WM=ROOT/'data/avito_mechatronics_price_watermarks_20261130_result.json'
BOARD_SRC=ROOT/'data/avito_boards_original_photos_20261127_sources.json'
BOARD_LIST=ROOT/'data/avito_boards_listing_20261127_result.json'
NUMBER_LOG=ROOT/'data/avito_unified_board_numbers_title_20261130_result.json'
PHOTO_CACHE=ROOT/'data/photo_upload_cache.json'
BARE_WATERMARKS=ROOT/'data/avito_dq200_watermarks_20261126_result.json'
OUT=ROOT/'data/avito_promoted_clean_export_20261130_result.json'
ARCHIVE_NAME='LEOPARTS_Avito_promoted_clean_originals_2026-11-30.zip'
ARCHIVE=ROOT/'data'/ARCHIVE_NAME
FEED_ID_M='leoparts-avito-mechatronics-dq200-all-boards-20261130-01'
FEED_ID_B='leoparts-avito-electronic-boards-20261127-01'
KNOWN={8608623767:FEED_ID_M,8580863654:FEED_ID_B,
       8312205273:'avito_feed.xlsx',
       8477970233:'avito_dq200_new_20261126.xlsx'}
BASE='https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/'

def check(ok,msg):
    if not ok:raise RuntimeError(msg)
def canonical(d):
    return json.dumps(d,ensure_ascii=False,sort_keys=True,indent=2)+'\n'
def sha(v):return hashlib.sha256(v).hexdigest()
def get_local_repo_or_url(repo_path,url,expected):
    candidates=[]
    if repo_path: candidates.append(ROOT/repo_path)
    if url:
        name=unquote(urlsplit(url).path.rsplit('/',1)[-1])
        stem=name.split('_')[0]
        candidates.extend([ROOT/'photos'/stem/name, ROOT/'photos_avito'/stem/name])
    for file in candidates:
        if file.is_file():
            blob=file.read_bytes()
            if expected and sha(blob)!=expected:continue
            check(len(blob)>100,'Source is too small')
            return blob,str(file.relative_to(ROOT))
    check(url and url.startswith(BASE),'Untrusted or missing source image URL')
    r=requests.get(url,timeout=75,headers={'Cache-Control':'no-cache'})
    r.raise_for_status()
    check(len(r.content)>100,'Empty source image')
    if expected:check(sha(r.content)==expected,'Original source SHA mismatch: '+url.rsplit('/',1)[-1])
    return r.content,url

def file_ending(path):
    p=unquote(urlsplit(path).path)
    ext=Path(p).suffix.lower()
    check(ext in {'.png','.jpg','.jpeg','.webp'},'Source unsupported image type '+ext)
    return ext

def add_clean(dest,source,out,repo_path=None,expected=None,watermarked_url=None,variant=None,availability='visible'):
    raw,read_from=get_local_repo_or_url(repo_path,source,expected)
    # No lossy re-encoding, inpainting, logo replacement, retouching.
    dest[out]=raw
    return {'archive_path':out,'sku_or_variant':variant,
            'is_pre_watermark_original':True,'byte_for_byte_copy':True,
            'original_source_url':source,'local_original_repo_path':repo_path,
            'source_verified_sha256':sha(raw),
            'source_sha_expected':expected,'was_watermarked_url':watermarked_url,
            'gallery_status':availability,'source_read_from':read_from}

def resolve_mech(current_urls, wm_log,board_sources,number_log, cache):
    by_wm={x['watermarked']:x for x in wm_log['watermark_audit']}
    board_numbers={x['sku']:x for x in board_sources if x['repository_path'].endswith('_2.png')}
    d_original=cache['0AM927769D_2.png']['url']
    D={'repository_path':'photos/0AM927769D/0AM927769D_2.png',
       'source_url':d_original,
       'sha256':number_log['D_watermark_audit']['sha_before']}
    mapping={}
    for u in current_urls:
        if u in by_wm:
            x=by_wm[u]
            original=x['original']
            name=unquote(urlsplit(original).path.rsplit('/',1)[-1])
            key=name.split('_1.')[0] if '_1.' in name else name.split('_2.')[0]
            rpath= ('photos_avito/'+key+'/'+name) if (name=='0am325025HX_1.jpg') else ('photos/'+key+'/'+name)
            mapping[u]={'source_url':original,'sha256':x['source_sha256'],
                        'repository_path':rpath,'variant':x['variant']}
        elif 'avito-unified-dq200-number-D-' in u:
            mapping[u]={**D,'variant':'plate number D'}
        else:
            match=re.search(r'0AM927769([EFGK])_2-wm',u)
            check(match is not None,'Unrecognized clean original mapping for mechatronic gallery photo '+u)
            key='0AM927769'+match.group(1)
            x=board_numbers[key]
            mapping[u]={**x,'variant':'plate number '+match.group(1)}
    return mapping

def read_verified_feed():
    release=gh('GET','/releases/tags/product-photos').json()
    current=board_mod.release_asset(release,'avito_tools_feed.xml')
    raw=board_mod.exact_asset_bytes(current)
    _,ads=board_mod.original_ads(raw)
    check(FEED_ID_M in ads and FEED_ID_B in ads,'Two promoted listings not found in current feed')
    return release,{fid:ET.fromstring(ads[fid]) for fid in (FEED_ID_M,FEED_ID_B)}

def extract_original_bare_galleries(release, watermark_report):
    '''Verify current isolated/primary Avito XLSX gallery photos, map to original
    non-watermarked files from the deterministic watermark ledger.'''
    from avito_feed import SHEET_ADS,FIRST_DATA_ROW,COL_ID,COL_AVITO_ID,COL_IMAGE_URLS
    result={}
    expected_ids={'avito_feed.xlsx':8312205273,
                  'avito_dq200_new_20261126.xlsx':8477970233}
    for feedname, avito_id in expected_ids.items():
        asset=board_mod.release_asset(release,feedname)
        raw=board_mod.exact_asset_bytes(asset)
        wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        try:
            matches=[]
            for row in wb[SHEET_ADS].iter_rows(min_row=FIRST_DATA_ROW,values_only=True):
                if feedname=='avito_feed.xlsx':
                    if str(row[COL_AVITO_ID-1] or '')==str(avito_id) or str(row[COL_ID-1] or '')=='0am325025H':
                        matches.append(row)
                else:
                    if str(row[COL_ID-1] or '')=='leoparts-avito-dq200-cover-20261126-01':
                        matches.append(row)
            check(len(matches)==1,'Exact existing Avito Excel listing row unavailable '+feedname)
            row=matches[0]
            urls=[x.strip() for x in str(row[COL_IMAGE_URLS-1] or '').splitlines() if x.strip()]
            check(len(urls)==7,'Original active gallery must have seven items '+feedname)
        finally:
            wb.close()
        old_urls=watermark_report['desired'][feedname]
        original_urls=watermark_report['original'][feedname]
        check(urls==old_urls,'Published gallery for '+feedname+' has changed since source-original map')
        check(len(original_urls)==7 and len(old_urls)==7,'Watermark source count differs')
        result[avito_id]=[]
        for n,(old_url,original_url) in enumerate(zip(old_urls,original_urls),1):
            original=watermark_report['images'][original_url]
            check(original['protected_url']==old_url,
                  'An existing watermarked file lacks a validated source original')
            result[avito_id].append({'position':n,'original':original_url,
                 'watermarked':old_url,
                 'sha256':original['original_sha256']})
    return result

def export():
    check(os.getenv('GITHUB_REF')=='refs/heads/main','Only current main branch')
    inv=json.loads(INV.read_text(encoding='utf-8'))
    promoted={int(x['id']) for x in inv['promoted']}
    check(set(KNOWN)<=promoted,'Previously paid two Avito ads not confirmed active in live inventory')
    check(not (promoted-set(KNOWN)),
          'Other active promoted ads exist; explicit extra mappings required: '+repr(sorted(promoted-set(KNOWN))))
    release,ads=read_verified_feed()
    wm=json.loads(MECH_WM.read_text())
    bs=json.loads(BOARD_SRC.read_text())['sources']
    bl=json.loads(BOARD_LIST.read_text())
    num=json.loads(NUMBER_LOG.read_text())
    cache=json.loads(PHOTO_CACHE.read_text())
    old_wm=json.loads(BARE_WATERMARKS.read_text())
    bare_gallery=extract_original_bare_galleries(release,old_wm)
    burls=bl['gallery_urls']
    check(len(burls)==len(bs)==18,'Board canonical photo sources not aligned')
    promoted_dir={
     8312205273:'01_8312205273_Мехатроник_без_платы',
     8477970233:'02_8477970233_Мехатроник_без_платы',
     8580863654:'03_8580863654_Платы_DQ200',
     8608623767:'04_8608623767_Мехатроники_с_платами'
    }
    photos={}
    lines=[]
    meta={
       'created_at_utc':datetime.now(timezone.utc).isoformat(),
       'purpose':'Sources for designer to optimize Avito ads (read-only export)',
       'source_inventory_checked_at_utc':inv['checked_at_utc'],
       'advertisement_ids':sorted(promoted),
       'source_promotion_inventory_coverage':{'scanned':inv['active_seller_items_scanned'],
           'verified':inv['verified'],'unverified':inv['unverified_count'],
           'all_confirmed_promotions_included':len(promoted)==len(KNOWN)},
       'warning':'All files are pre-added-watermark originals, not pixel-erased derivatives. Any mark baked into the original design remains. None of the Avito listings, fees, prices, photos or active feed assets was modified.',
       'read_only_to_avito':True,
       'assets':[],
    }
    # Reuse the actual earlier pre-watermark source images of both separate
    # bare hydraulic mechatronic Avito listings. No editing/inpainting.
    for adid in (8312205273,8477970233):
        for x in bare_gallery[adid]:
            url=x['original']
            name=unquote(urlsplit(url).path.rsplit('/',1)[-1])
            ext=file_ending(url)
            out=f'{promoted_dir[adid]}/01_Текущая_галерея_без_водяных_знаков/{x["position"]:02d}_{Path(name).stem}{ext}'
            meta['assets'].append(add_clean(photos,url,out,expected=x['sha256'],
                 watermarked_url=x['watermarked'],variant='мехатроник без платы'))
    ad=ads[FEED_ID_M]
    urls=[x.get('url') for x in ad.findall('Images/Image')]
    check(len(urls)==10,'Current mechatronic gallery is not 10 images')
    originals=resolve_mech(urls,wm,bs,num,cache)
    for n,url in enumerate(urls,1):
        x=originals[url]
        ext=file_ending(x['source_url'])
        label=x['variant'].replace(' ','_').replace('/','_')
        filename=f'{n:02d}_{label}{ext}'
        out=f'{promoted_dir[8608623767]}/01_Текущая_галерея_без_водяных_знаков/{filename}'
        meta['assets'].append(add_clean(photos,x['source_url'],out,
             repo_path=x['repository_path'],expected=x['sha256'],
             watermarked_url=url,variant=x['variant']))
    board=ads[FEED_ID_B]
    current_board=[x.get('url') for x in board.findall('Images/Image')]
    check(current_board==burls or current_board==burls[:10],
          'Active board feed gallery differs from expected canonical source mapping')
    # Avito accepts first ten images from category; include complete original
    # 18-image source set, with 8 extras marked so designer can choose.
    for n,url in enumerate(burls,1):
        source=bs[n-1]
        check(url==bl['gallery_urls'][n-1],'Board source ordering differs')
        ext=file_ending(source['source_url'])
        variant=source['sku']
        visibility='first_10_visible_in_avito' if n<=10 else 'source_only_beyond_avito_10_photo_limit'
        dir_name='01_Текущая_галерея_без_водяных_знаков' if n<=10 else '02_Дополнительные_исходники_не_в_галерее'
        out=f'{promoted_dir[8580863654]}/{dir_name}/{n:02d}_{variant}{ext}'
        meta['assets'].append(add_clean(photos,source['source_url'],out,
            repo_path=source['repository_path'],expected=source['sha256'],
            watermarked_url=url,variant=variant,availability=visibility))
    title={
        str(8608623767):ads[FEED_ID_M].findtext('Title'),
        str(8580863654):ads[FEED_ID_B].findtext('Title')}
    expected_counts={8312205273:7,8477970233:7,8580863654:10,8608623767:10}
    for aid in sorted(promoted):
        count=sum(x['archive_path'].startswith(promoted_dir[aid]+'/01_') for x in meta['assets'])
        check(count==expected_counts[aid],
              'Expected complete current gallery missing for '+str(aid))
    meta['image_count']=len(meta['assets'])
    meta['current_gallery_count']=34
    meta['extra_source_count']=8
    meta['feed_titles']=title
    manifest=canonical(meta).encode('utf-8')
    guide=(
       'ФОТО ДЛЯ ДИЗАЙНЕРА | LEOPARTS — АВИТО\n\n'
       'В архиве исходные версии снимков (до наложения дополнительных водяных знаков).\n'
       'Мехатроник без платы №8312205273: 7 кадров текущей галереи.\n'
       'Мехатроник без платы №8477970233: 7 кадров текущей галереи.\n'
       'Общая карточка мехатроников с платами №8608623767: 10 кадров.\n'
       'Электронные платы DQ200: 10 кадров текущей галереи и ещё 8 исходников '
       'из фида, которые Авито не показывает из-за лимита в 10 фото.\n'
       'Все фотографии скопированы без перерисовки, сжатия, удаления деталей, '
       'изменения размеров или правок оригиналов.\n'
       'Если надписи/фирменные элементы были частью исходного дизайна, они остались: '
       'для их удаления нужен исходный редактируемый макет.\n'
       'Не путайте архив с обновлением карточек — это только копии для работы дизайнера.\n'
       'Подробная привязка по каждой фотографии и SHA-256 — manifest.json.\n'
    ).encode('utf-8')
    ARCHIVE.parent.mkdir(exist_ok=True,parents=True)
    with zipfile.ZipFile(ARCHIVE,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as pack:
        for name,b in photos.items():pack.writestr(name,b)
        pack.writestr('manifest.json',manifest)
        pack.writestr('ПРОЧИТАЙТЕ_ДИЗАЙНЕРУ.txt',guide)
    zipbytes=ARCHIVE.read_bytes()
    check(len(zipbytes)>10000,'Zip unexpectedly small')
    with zipfile.ZipFile(io.BytesIO(zipbytes)) as zipread:
        check(zipread.testzip() is None,'Archive failed integrity test')
        check(len(zipread.namelist())==len(photos)+2,'Archive file count differs')
    archive_hash=sha(zipbytes)
    existing=[a for a in release.get('assets',[]) if a['name']==ARCHIVE_NAME]
    check(not existing,'Design archive name already exists; no blind overwrite')
    url=release['upload_url'].split('{',1)[0]
    response=gh('POST',url,
          params={'name':ARCHIVE_NAME},data=zipbytes,
          headers={'Content-Type':'application/zip'})
    uploaded=response.json()
    check(uploaded.get('name')==ARCHIVE_NAME,'New release asset name mismatch')
    check(uploaded.get('size')==len(zipbytes),'Uploaded file byte count mismatch')
    public=uploaded.get('browser_download_url')
    check(public and public.endswith('/'+ARCHIVE_NAME),
          'Unexpected downloadable archive URL')
    report={'status':'created_new_standalone_design_archive','created_at_utc':meta['created_at_utc'],
      'promoted_item_ids':sorted(promoted),'promoted_count':len(promoted),
      'image_count':len(photos),'current_gallery_count':34,'extra_source_count':8,
      'source_originals_without_additional_watermarks':True,
      'archive_sha256':archive_hash,'archive_size_bytes':len(zipbytes),
      'archive_filename':ARCHIVE_NAME,'archive_url':public,
      'release_asset_id':uploaded['id'],'all_avito_items_unchanged':True,
      'avito_api_reads':0,'avito_api_writes':0,'changed_current_feed_assets':0,
      'added_new_only_release_asset':True,'inventory_unverified':inv['unverified_count'],
      'inventory_verified':inv['verified']}
    cp.write_json(OUT,report)
    cp.checkpoint([OUT],live=True)
    print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__': export()
