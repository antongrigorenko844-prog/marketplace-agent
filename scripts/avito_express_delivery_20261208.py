"""Append the owner-approved delivery slide to existing active Avito offers only."""
from __future__ import annotations
import io,json,re,copy
from pathlib import Path
from xml.etree import ElementTree as ET
from openpyxl import load_workbook
import avito_feed as af
import avito_client as av
import content_manifest as cm
from scripts import avito_dq200_watermarks_20261126 as books
from scripts import avito_boards_listing_20261127 as boards
from scripts import avito_designer_galleries_20261205 as safe
p=books.p
ROOT=books.ROOT
REPORT=ROOT/'data/avito_express_delivery_20261208_result.json'
ASSET=ROOT/'assets/express_delivery_leoparts.png'
EXPECTED='9c8147e81b14ec58d4cbbf4eec72fdce617e6638b6a59f0985a18b28af678cc4'
PRIMARY=books.PRIMARY
FILES=(PRIMARY,books.ISOLATED,boards.ASSET)
KNOWN={8276437673,8294158112,8302770239,8312205273,8347440081,8396041349,
       8396258649,8433757157,8469152964,8477970233,8546015515,8548835790,
       8575177586,8580863654,8608623767,8595362734,8252041186}
sha,require=books.sha,books.require
J={'status':'preflight','owner_approved':True,'commercial_field_changes':0,
   'paid_services':0,'order_writes':0,'targets':{},'feeds':{}}

def save():
    J['checked_utc']=p.stamp()
    p.write_json(REPORT,J)
    print(json.dumps({'status':J['status'],'targets':J['targets']},ensure_ascii=False),flush=True)

def eligible(title):
    t=str(title or '').strip().casefold()
    if re.match(r'^(мехатроник|мехатроники)(?:\s|$)',t):return True
    if re.match(r'^(?:(?:электронная|электронные)\s+)?(?:плата|платы)(?:\s|$)',t):
        return bool(re.search(r'мехатроник|dsg|dq\d|дсг|0am927769|0cw|02e927',t))
    return False

def rows(raw,name):
    if name==boards.ASSET:
        _,adblobs=boards.original_ads(raw)
        out=[]
        for fid,blob in adblobs.items():
            n=ET.fromstring(blob)
            if not eligible(n.findtext('Title')):continue
            g=n.findall('Images/Image')
            out.append({'fid':fid,'avid':str(n.findtext('AvitoId') or ''),
                        'title':n.findtext('Title'),'urls':[x.get('url') for x in g]})
        return out
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
    try:
        out=[]
        for n,r in enumerate(book[af.SHEET_ADS].iter_rows(min_row=af.FIRST_DATA_ROW,values_only=True),af.FIRST_DATA_ROW):
            if not eligible(r[af.COL_TITLE-1]):continue
            fid=str(r[af.COL_ID-1] or '').strip()
            if not fid:continue
            out.append({'fid':fid,'avid':str(r[af.COL_AVITO_ID-1] or '').strip(),
                        'title':r[af.COL_TITLE-1],
                        'urls':[u.strip() for u in str(r[af.COL_IMAGE_URLS-1] or '').splitlines() if u.strip()]})
        return out
    finally:book.close()

def patch(raw,name,row,desired,aid):
    if name==boards.ASSET:
        _,blobs=boards.original_ads(raw)
        blob=blobs[row['fid']]
        images=ET.Element('Images')
        for u in desired:ET.SubElement(images,'Image',{'url':u})
        replaced,count=safe.IMAGE_BLOCK.subn(lambda _:ET.tostring(images,encoding='utf-8'),blob)
        require(count==1 and raw.count(blob)==1,'Ambiguous XML gallery')
        new=raw.replace(blob,replaced,1)
        _,after=boards.original_ads(new)
        require(set(after)==set(blobs) and all(after[k]==v for k,v in blobs.items() if k!=row['fid']),'Other XML ads changed')
        a,b=ET.fromstring(blob),ET.fromstring(after[row['fid']])
        require([x.get('url') for x in b.findall('Images/Image')]==desired,'XML gallery mismatch')
        a.remove(a.find('Images'));b.remove(b.find('Images'))
        require(ET.tostring(a)==ET.tostring(b),'Unrelated XML fields changed')
        return new
    books.patcher.SKU=row['fid'];books.patcher.AV=int(aid)
    n,prior=books.patcher.avito_row(raw)
    require(str(prior[af.COL_IMAGE_URLS-1] or '').splitlines()==row['urls'],'Workbook gallery changed')
    return books.patcher.patch_avito(raw,n,'\n'.join(desired))

def main():
    require(sha(ASSET.read_bytes())==EXPECTED,'Source PNG digest mismatch')
    p.current_main()
    profile=boards.profile()
    fingerprint=boards.account_config_fingerprint(profile)
    registered={f['feed_url'] for f in profile['feeds_data']}
    J['unhandled_feeds']=[u for u in registered if u not in {boards.BASE+n for n in FILES}]
    account=boards.api('GET','/core/v1/accounts/self')['id']
    active=av.list_all_items(statuses=['active'])
    relevant={str(x['id']):x for x in active if eligible(x.get('title'))}
    # Historical IDs are only hints: live active listing + title are required.
    J['active_scanned']=len(active);J['eligible_active']=len(relevant)
    J['inactive_or_changed_known_ids']=sorted(KNOWN-{int(x) for x in relevant})
    details={}
    for aid,x in relevant.items():
        q=boards.api('GET',f'/core/v1/accounts/{account}/items/{aid}/')
        if q.get('status')=='active':details[aid]=q
        J['targets'][aid]={'title':x['title'],'status':'no_verified_feed_binding'}
    snapshots={}
    for name in FILES:
        if boards.BASE+name not in registered:continue
        oldid,raw=safe.public_snapshot(name)
        snapshots[name]=(oldid,raw,rows(raw,name))
    # Verify exact account binding, do not create/activate missing ads.
    candidates={}
    for name,(oldid,raw,rs) in snapshots.items():
        for row in rs:
            fid=row['fid']
            possible=[aid for aid,q in details.items()
                      if row['avid']==aid or str(q.get('autoload_item_id') or '')==fid]
            if len(possible)!=1:continue
            aid=possible[0]
            if row['avid'] and row['avid']!=aid:continue
            try:books.exact_binding(fid,int(aid))
            except Exception:
                J['targets'][aid]['status']='binding_not_verified';continue
            if aid in candidates:
                candidates[aid]=None
                J['targets'][aid]['status']='multiple_feed_rows'
            else:candidates[aid]=(name,row)
    # Local primary feed and content manifest must preserve prior media as well.
    local=books.LOCAL.read_bytes()
    localrows={r['fid']:r for r in rows(local,PRIMARY)}
    manifest=json.loads(books.MAN.read_text())
    original_manifest=copy.deepcopy(manifest)
    plan={}
    for aid,pair in candidates.items():
        if pair is None:continue
        name,row=pair;old=row['urls'];t=J['targets'][aid]
        t.update(feed=name,feed_id=row['fid'],before=len(old))
        if not old or any(not u or not u.startswith('https://') for u in old):
            t['status']='invalid_existing_gallery';continue
        if any('leoparts-express-delivery-20261208-' in u for u in old):
            t.update(status='already_in_feed',after=len(old));continue
        if len(old)>=af.AVITO_MAX_PHOTOS:
            t['status']='gallery_full_preserved';continue
        if name==PRIMARY:
            lr=localrows.get(row['fid'])
            if not lr or lr['urls']!=old:
                t['status']='local_public_gallery_drift';continue
            ms=manifest['products'].get(row['fid'],{}).get('sources',{}).get('avito')
            if ms is not None and ms!=old:
                t['status']='manifest_gallery_drift';continue
        plan[aid]=pair;t['status']='ready'
    J['status']='plan_verified';save()
    if not plan:
        J['status']='no_safe_changes';save();return
    wm,proof=books.watermark(ASSET.read_bytes())
    name='leoparts-express-delivery-20261208-'+sha(wm)[:16]+'.png'
    a=books.upload(books.release(),name,wm,'image/png')
    url=a['browser_download_url'];J['banner']={'source_sha256':EXPECTED,'watermarked_sha256':sha(wm),'url':url,'proof':proof}
    patched={n:raw for n,(_,raw,_) in snapshots.items()}
    for aid,(name,row) in plan.items():
        desired=row['urls']+[url]
        patched[name]=patch(patched[name],name,row,desired,aid)
        if name==PRIMARY:
            local=patch(local,PRIMARY,localrows[row['fid']],desired,aid)
            m=manifest['products'].setdefault(row['fid'],{})
            m.setdefault('sources',{})['avito']=desired
        J['targets'][aid]['after']=len(desired)
    # Validate complete feed and canonical sources before promoting any feed.
    for name,(oldid,raw,_) in snapshots.items():
        if patched[name]==raw:continue
        new=patched[name];digest=sha(new);stem,ext=name.rsplit('.',1)
        stage=f'{stem}.express_20261208_{oldid}_{digest[:16]}.{ext}'
        backup=f'{stem}.before_express_20261208_{oldid}.{ext}'
        mime='application/xml' if name==boards.ASSET else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        st=books.upload(books.release(),stage,new,mime)
        J['feeds'][name]={'old_id':oldid,'old_sha':sha(raw),'new_id':st['id'],
                          'new_sha':digest,'stage':stage,'backup':backup}
    J['status']='staged';save()
    p.checkpoint([REPORT],live=True)
    try:
        for name,step in J['feeds'].items():
            p.current_main();safe.promote(name,step)
        for name,step in J['feeds'].items():safe.check_source_file(name,step)
        require(boards.account_config_fingerprint(boards.profile())==fingerprint,'Autoload profile changed')
        # Exact gallery readback from public feed, not merely an accepted write.
        for name in J['feeds']:
            _,raw=safe.public_snapshot(name)
            after={r['fid']:r for r in rows(raw,name)}
            for aid,(n,row) in plan.items():
                if n==name:
                    require(after[row['fid']]['urls']==row['urls']+[url],'Gallery readback mismatch')
                    J['targets'][aid]['status']='public_feed_verified'
        p.current_main()
        books.LOCAL.write_bytes(local)
        p.write_json(books.MAN,manifest)
        cm.load()
        J['status']='public_feeds_verified_avito_import_pending'
        save();p.checkpoint([REPORT,books.LOCAL,books.MAN],live=True)
    except Exception:
        J['status']='rollback_required';save()
        errors=[]
        for name,step in reversed(list(J['feeds'].items())):
            try:safe.rollback(name,step)
            except Exception as e:errors.append(name+': '+type(e).__name__)
        J['rollback_errors']=errors
        J['status']='rollback_incomplete' if errors else 'rolled_back'
        save();raise
    # Avito processes its registered feeds asynchronously; report what can be read now.
    for aid in plan:
        try:
            d=boards.api('GET',f'/core/v1/accounts/{account}/items/{aid}/')
            photos=d.get('images') or d.get('photos') or []
            J['targets'][aid]['live_status']=d.get('status')
            J['targets'][aid]['live_photo_count_returned']=len(photos)
            values=[v if isinstance(v,str) else v.get('url') or v.get('large') or v.get('big') for v in photos]
            J['targets'][aid]['live_exact_banner_verified']=url in values
        except Exception as e:J['targets'][aid]['live_read_error']=type(e).__name__
    save()

if __name__=='__main__':
    try:main()
    except Exception as e:
        J['error']=str(e)[:400]
        if J['status'] not in ('rolled_back','rollback_incomplete'):J['status']='error'
        save();raise
