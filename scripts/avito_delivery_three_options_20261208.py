"""Replace only verified former delivery graphics, append only for current promoted ads with free photo slots.
Owner approved exact 3-option image, 2026-12-08. No other listing fields or paid services changed."""
from __future__ import annotations
import concurrent.futures, io, json, copy, re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from openpyxl import load_workbook
import avito_client as av
import avito_feed as af
import content_manifest as cm
from scripts import avito_express_delivery_20261208 as old
from scripts import avito_dq200_watermarks_20261126 as books
from scripts import avito_boards_listing_20261127 as boards
from scripts import avito_designer_galleries_20261205 as safe
p=books.p; ROOT=books.ROOT; require=books.require; sha=books.sha
ASSET=ROOT/'assets/delivery_three_options_20261208.png'
EXPECTED='c0f8182f48e0b804c7a3a5db9fde298cd2ea9991d606190ce5fe8c7368d463ee'
REPORT=ROOT/'data/avito_delivery_three_options_20261208_result.json'
FILES=old.FILES
# Both former card designs were visually inspected. Also include their exact
# previously generated watermarked counterparts and the earlier express banner.
OLD_SHA={
'2981bd40d43239dc953dea4f3c78b043ba2bf57e0bc2f8cd7886a2a822409b2a',
'adbbeb15892c03549fad5f8f4c2b4d199f4d2ad48aa6234a7b091e31e963e083',
'f046f69c8eb1c4527f5600c8319b2151a5eb8289deabaa39f96055430d8b7101',
'9c8147e81b14ec58d4cbbf4eec72fdce617e6638b6a59f0985a18b28af678cc4',
'7a408bc9282c17118b3f39c5195dc118f8b24ed8c2e28e5bf1b6357abdbce41b'}
OLD_NAMES={
'2981bd40d43239dc953dea4f3c78b043ba2bf57e0bc2f8cd7886a2a822409b2a.png',
'avito-dq200-20261126-07-adbbeb1589.png',
'avito-dq200-wm-v1-adbbeb15892c0354-f046f69c8eb1.png',
'leoparts-express-delivery-20261208-7a408bc9282c1711.png',
'07_avito_delivery.png','express_delivery_leoparts.png'}
J={'status':'preflight','source_sha256':EXPECTED,'owner_approved':True,'commercial_field_changes':0,'paid_services':0,'order_writes':0,'targets':{},'feeds':{}}
def save():
    J['checked_utc']=p.stamp();p.write_json(REPORT,J)
    print('DELIVERY',J['status'],len(J['targets']),flush=True)
def all_rows(raw,name):
    if name==boards.ASSET:
        _,blobs=boards.original_ads(raw);out=[]
        for fid,blob in blobs.items():
            n=ET.fromstring(blob);g=n.findall('Images/Image')
            out.append({'fid':fid,'avid':str(n.findtext('AvitoId') or ''),'title':n.findtext('Title'),
                        'urls':[x.get('url') for x in g]})
        return out
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
    try:
        out=[]
        for n,r in enumerate(book[af.SHEET_ADS].iter_rows(min_row=af.FIRST_DATA_ROW,values_only=True),af.FIRST_DATA_ROW):
            fid=str(r[af.COL_ID-1] or '').strip()
            if not fid:continue
            out.append({'fid':fid,'avid':str(r[af.COL_AVITO_ID-1] or '').strip(),'title':r[af.COL_TITLE-1],
                        'urls':[u.strip() for u in str(r[af.COL_IMAGE_URLS-1] or '').splitlines() if u.strip()]})
        return out
    finally:book.close()
def main():
    require(sha(ASSET.read_bytes())==EXPECTED,'Exact selected PNG digest mismatch')
    p.current_main()
    profile=boards.profile();fingerprint=boards.account_config_fingerprint(profile)
    registered={f['feed_url'] for f in profile['feeds_data']}
    J['unhandled_feeds']=sorted(registered-{boards.BASE+n for n in FILES})
    require(not J['unhandled_feeds'],'An unknown registered feed requires separate inspection')
    release=books.release()
    digests={a['name']:str(a.get('digest') or '').removeprefix('sha256:') for a in release.get('assets',[])}
    def is_old(u):
        if not u:return False
        parsed=urlsplit(u)
        if parsed.scheme!='https' or parsed.hostname not in ('github.com','raw.githubusercontent.com'):return False
        if 'antongrigorenko844-prog/marketplace-agent/' not in parsed.path:return False
        name=parsed.path.rsplit('/',1)[-1]
        return name in OLD_NAMES or digests.get(name) in OLD_SHA
    account=boards.api('GET','/core/v1/accounts/self')['id']
    active=av.list_all_items(statuses=['active'])
    J['active_scanned']=len(active)
    def detail(row):
        aid=str(row['id'])
        try:
            d=boards.api('GET',f'/core/v1/accounts/{account}/items/{aid}/')
            if d.get('status')!='active':return aid,None,'not_active'
            return aid,d,None
        except Exception as e:return aid,None,type(e).__name__
    details={};errors={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for aid,d,e in pool.map(detail,active):
            if d is not None:details[aid]=d
            else:errors[aid]=e
    J['live_detail_errors']=errors
    promoted={aid for aid,d in details.items() if any(isinstance(v,dict) and (v.get('vas_id') or v.get('slug') or v.get('title')) for v in d.get('vas') or [])}
    J['promoted_ids']=sorted(promoted)
    snapshots={}
    for name in FILES:
        if boards.BASE+name not in registered:continue
        oldid,raw=safe.public_snapshot(name);snapshots[name]=(oldid,raw,all_rows(raw,name))
    local=books.LOCAL.read_bytes()
    localrows={r['fid']:r for r in all_rows(local,books.PRIMARY)}
    manifest=json.loads(books.MAN.read_text())
    # First inventory all existing media references and exact active bindings.
    mapped={};eligible_by_fid={}
    for name,(oldid,raw,rows) in snapshots.items():
        for row in rows:
            fid=row['fid'];urls=row['urls']
            matched=[i for i,u in enumerate(urls) if is_old(u)]
            possible=[aid for aid,d in details.items() if row['avid']==aid or str(d.get('autoload_item_id') or '')==fid]
            if not matched and not any(a in promoted for a in possible):continue
            if len(possible)!=1:
                J['targets'][name+':'+fid]={'status':'binding_not_resolved','old_positions':[i+1 for i in matched],'title':row['title']};continue
            aid=possible[0]
            if row['avid'] and row['avid']!=aid:continue
            if aid in mapped:mapped[aid]=None;continue
            mapped[aid]=(name,row,matched)
    for aid in promoted:
        J['targets'][aid]={'title':details[aid].get('title'),'promoted':True,'status':'no_verified_feed_binding'}
    plan={}
    for aid,pair in mapped.items():
        if pair is None:
            J['targets'][aid]={'status':'multiple_feed_rows'};continue
        name,row,matched=pair;urls=row['urls']
        t={'title':details[aid].get('title') or row['title'],'promoted':aid in promoted,'feed':name,'feed_id':row['fid'],
           'before':len(urls),'old_delivery_positions':[i+1 for i in matched]}
        J['targets'][aid]=t
        if not urls or any(not u or not u.startswith('https://') for u in urls):t['status']='invalid_existing_gallery';continue
        try:books.exact_binding(row['fid'],int(aid))
        except Exception:t['status']='binding_not_verified';continue
        if 0 in matched:t['status']='delivery_is_cover_preserved';continue
        if any('leoparts-delivery-three-options-20261208-' in u for u in urls):t['status']='already_updated';continue
        if not matched and len(urls)>=af.AVITO_MAX_PHOTOS:t['status']='full_no_identified_delivery_preserved';continue
        if name==books.PRIMARY:
            lr=localrows.get(row['fid'])
            if not lr or lr['urls']!=urls:t['status']='local_public_gallery_drift';continue
            ms=manifest['products'].get(row['fid'],{}).get('sources',{}).get('avito')
            if ms is not None and ms!=urls:t['status']='manifest_gallery_drift';continue
        plan[aid]=(name,row,matched);t['status']='ready'
    J['status']='plan_verified';save()
    if not plan:J['status']='no_safe_changes';save();return
    wm,proof=books.watermark(ASSET.read_bytes())
    image_name='leoparts-delivery-three-options-20261208-'+sha(wm)[:16]+'.png'
    asset=books.upload(books.release(),image_name,wm,'image/png')
    url=asset['browser_download_url'];J['banner']={'source_sha256':EXPECTED,'watermarked_sha256':sha(wm),'url':url,'proof':proof}
    patched={n:raw for n,(_,raw,_) in snapshots.items()};wanted={}
    for aid,(name,row,matched) in plan.items():
        before=row['urls']
        if matched:
            desired=[(url if i==matched[0] else u) for i,u in enumerate(before) if i not in matched[1:]]
        else:desired=before+[url]
        require(desired[0]==before[0] and 1<=len(desired)<=af.AVITO_MAX_PHOTOS,'Cover/count changed unexpectedly')
        require([u for u in desired if u!=url]==[u for i,u in enumerate(before) if i not in matched],'Unrelated photo lost/reordered')
        patched[name]=old.patch(patched[name],name,row,desired,aid);wanted[aid]=desired
        if name==books.PRIMARY:
            local=old.patch(local,books.PRIMARY,localrows[row['fid']],desired,aid)
            manifest['products'].setdefault(row['fid'],{}).setdefault('sources',{})['avito']=desired
        J['targets'][aid].update(after=len(desired),replaced=len(matched),appended=not matched)
    # All feed edits are restricted to gallery cells. Stage and back up the
    # registered files first, then compare each live public source byte-for-byte.
    for name,(oldid,raw,_) in snapshots.items():
        if patched[name]==raw:continue
        new=patched[name];digest=sha(new);stem,ext=name.rsplit('.',1)
        stage=f'{stem}.delivery3_20261208_{oldid}_{digest[:16]}.{ext}'
        backup=f'{stem}.before_delivery3_20261208_{oldid}.{ext}'
        mime='application/xml' if name==boards.ASSET else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        st=books.upload(books.release(),stage,new,mime)
        J['feeds'][name]={'old_id':oldid,'old_sha':sha(raw),'new_id':st['id'],'new_sha':digest,'stage':stage,'backup':backup}
    J['status']='staged';save();p.checkpoint([REPORT],live=True)
    try:
        for name,step in J['feeds'].items():
            p.current_main();safe.promote(name,step)
        for name,step in J['feeds'].items():safe.check_source_file(name,step)
        require(boards.account_config_fingerprint(boards.profile())==fingerprint,'Autoload profile changed')
        for name in J['feeds']:
            _,raw=safe.public_snapshot(name);after={r['fid']:r for r in all_rows(raw,name)}
            for aid,(n,row,matched) in plan.items():
                if name==n:
                    require(after[row['fid']]['urls']==wanted[aid],'Gallery readback mismatch')
                    J['targets'][aid]['status']='public_feed_verified'
        p.current_main();books.LOCAL.write_bytes(local);p.write_json(books.MAN,manifest);cm.load()
        J['status']='public_feeds_verified_avito_import_pending';save()
        p.checkpoint([REPORT,books.LOCAL,books.MAN],live=True)
    except Exception:
        J['status']='rollback_required';save();errs=[]
        for name,step in reversed(list(J['feeds'].items())):
            try:safe.rollback(name,step)
            except Exception as e:errs.append(name+': '+type(e).__name__)
        J['rollback_errors']=errs;J['status']='rollback_incomplete' if errs else 'rolled_back';save();raise
    for aid in plan:
        try:
            d=boards.api('GET',f'/core/v1/accounts/{account}/items/{aid}/')
            photos=d.get('images') or d.get('photos') or []
            vals=[v if isinstance(v,str) else v.get('url') or v.get('large') or v.get('big') for v in photos]
            J['targets'][aid].update(live_status=d.get('status'),live_exact_banner_verified=url in vals,live_photo_count_returned=len(vals))
        except Exception as e:J['targets'][aid]['live_read_error']=type(e).__name__
    J['updated_count']=len(plan);J['replaced_count']=sum(bool(x[2]) for x in plan.values());J['appended_count']=sum(not x[2] for x in plan.values())
    J['matching_policy']='Exact visually reviewed legacy delivery file names and byte digests; unrecognized full galleries preserved.'
    save()
if __name__=='__main__':
    try:main()
    except Exception as e:
        J['error']=str(e)[:400]
        if J['status'] not in ('rolled_back','rollback_incomplete'):J['status']='error'
        save();raise
