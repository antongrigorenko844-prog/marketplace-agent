"""Reconcile only the three sold-out two-bushing kit rows in the registered Avito feed."""
import hashlib, io, json, os, subprocess, time, zipfile
from pathlib import Path
from openpyxl import load_workbook
from scripts import avito_boards_listing_20261127 as av
from scripts.apply_dq200_prices_20261120 import gh, get_avito_asset, rename_asset
import requests

OLD='656721d215d91c7f44c74b297c2171a0e6a60789dabb0048e92f14041ceca45c'
NEW='6f96f73b884a57614a2f43d2b42d3f68f2eaeb5bf3068bab8b756104e8e658ad'
NAME='avito_feed.xlsx'
WANTED={'0am325025D':1,'0am325025u':1,'0am325025z':1,'0am325091e-set':0,'0am325091f-set':0,'vtulki-shtokov-2sht':0}
REMOVED={k for k,v in WANTED.items() if not v}
WATCH=[3964711787,8276593810,8424998901,8345137262,8415982473,8349295933,4125069388,4445230063]
EVIDENCE=Path(os.environ['RUNNER_TEMP'])/'bushing_result.json'
def write(status, **values):
    data.update(status=status, **values)
    EVIDENCE.write_text(json.dumps(data,ensure_ascii=False,indent=2))
    print('AVITO_BUSHINGS',json.dumps(data,ensure_ascii=False),flush=True)
def sha(b):return hashlib.sha256(b).hexdigest()
def require(c,m):
    if not c:raise RuntimeError(m)
def git(*args):
    return subprocess.check_output(['git',*args])
def mainfile(name):
    return git('show','origin/main:data/'+name)
def readstocks(raw,name,idx):
    w=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    try:
        ws=w['Товары'] if name=='master_control.xlsx' else w.active
        r={x[0]:x[idx] for x in ws.values if x[0] in WANTED}
        require(r==WANTED,'Main stock changed: '+name)
    finally:w.close()
def check_main(old):
    git('fetch','-q','origin','main:refs/remotes/origin/main')
    for file,i in [('master_control.xlsx',9),('ozon_catalog.xlsx',7)]:
        readstocks(mainfile(file),file,i)
    require(mainfile(NAME) in [old,new],'Main feed diverged')
def rows(raw):
    w=load_workbook(io.BytesIO(raw),data_only=False)
    try:
        result={}
        for i,r in enumerate(w['Объявления'].values,1):
            if i>=5 and r[3]:
                require(r[3] not in result,'Duplicate feed identifier')
                result[r[3]]=(i,r)
        return result
    finally:w.close()
def live():
    try:
        items=av.listing_snapshot()
        return {str(i):items.get(i) for i in WATCH}
    except Exception as e:
        return {'unavailable':type(e).__name__}
def cache_fix(old,new):
    doc=json.loads(old)
    require(doc[NAME]['hash'] in (OLD[:10],NEW[:10]),'Unexpected cache version')
    if doc[NAME]['hash']==NEW[:10]:return old
    doc[NAME]={'hash':NEW[:10],'url':av.PRIMARY+'?v='+NEW[:10]}
    out=old.replace(OLD[:10].encode(),NEW[:10].encode())
    require(json.loads(out)==doc,'Cache change is not isolated')
    return out
def sync_mirror(old):
    wt=Path(os.environ['RUNNER_TEMP'])/'bushing-mirror'
    git('worktree','add','--detach',str(wt),'origin/main')
    for attempt in range(3):
        check_main(old)
        git('-C',str(wt),'reset','--hard','origin/main')
        feed=wt/'data'/NAME; cache=wt/'data/photo_upload_cache.json'
        feed.write_bytes(new);cache.write_bytes(cache_fix(cache.read_bytes(),new))
        git('-C',str(wt),'add','--','data/'+NAME,'data/photo_upload_cache.json')
        if not subprocess.call(['git','-C',str(wt),'diff','--cached','--quiet']):
            return
        git('-C',str(wt),'-c','user.name=marketplace-agent-bot','-c','user.email=actions@users.noreply.github.com','commit','-qm','Omit three unavailable two-bushing kits from Avito source [skip ci]')
        if not subprocess.call(['git','-C',str(wt),'push','origin','HEAD:refs/heads/main']):
            return
    raise RuntimeError('Source mirror publication pending')
data={'removed':sorted(REMOVED),'native_writes':0}
new=Path('drafts/avito_bushing_stocktake_20261205.xlsx').read_bytes()
require(sha(new)==NEW,'Wrong candidate')
profile=av.profile()
require(av.PRIMARY in [x['feed_url'] for x in profile['feeds_data']],'Unregistered feed')
release, asset, old=get_avito_asset()
require(sha(old) in (OLD,NEW),'Public feed changed, rebase required')
check_main(old)
before_live=live()
write('preflight',native=before_live,feeds=[x['feed_url'] for x in profile['feeds_data']],schedule=av.schedule_key(profile['schedule']))
if sha(old)==OLD:
    was, now=rows(old),rows(new)
    require(set(was)-set(now)==REMOVED and set(now)<=set(was) and all(now[k]==was[k] for k in now),'Other rows differ')
    require('0am325025D-av' in now and now['0am325025D-av'][1][8]==3964711787 and {'0am325025u','0am325025z'}<=now.keys(),'Positive alias/group drift')
    with zipfile.ZipFile(io.BytesIO(old)) as a,zipfile.ZipFile(io.BytesIO(new)) as b:
        require(a.namelist()==b.namelist() and [k for k in a.namelist() if a.read(k)!=b.read(k)]==['xl/worksheets/sheet2.xml'],'Other sheet XML changed')
    stage='avito_feed.bushing-stocktake.'+NEW[:12]+'.xlsx'
    backup='avito_feed.before-bushing-stocktake.'+str(asset['id'])+'.xlsx'
    assets=release['assets'];matches=[a for a in assets if a['name']==stage]
    require(len(matches)<=1 and not any(a['name']==backup for a in assets),'Ambiguous release state')
    candidate=matches[0] if matches else gh('POST',release['upload_url'].split('{')[0],params={'name':stage},headers={'Content-Type':asset['content_type']},data=new).json()
    require(av.exact_asset_bytes(candidate)==new,'Staged bytes mismatch')
    check_main(old)
    _,current,current_bytes=get_avito_asset()
    require(asset['id']==current['id'] and current_bytes==old, 'Public source changed during staging')
    write('publishing',rows_before=len(was),rows_after=len(now),old_asset=asset['id'],new_asset=candidate['id'])
    rename_asset(asset['id'],backup)
    try:
        rename_asset(candidate['id'],NAME)
    except Exception:
        current=gh('GET','/releases/tags/product-photos').json()['assets']
        if not any(a['name']==NAME for a in current):
            rename_asset(asset['id'],NAME)
        raise
for attempt in range(8):
    r=requests.get(av.PRIMARY,params={'stock_revision':NEW[:12],'check':str(time.time_ns())},timeout=40)
    if r.ok and r.content==new:break
    time.sleep(3)
else:raise RuntimeError('Public feed readback pending')
write('public_verified',public_sha256=NEW,public_row_count=len(rows(new)))
sync_mirror(old)
git('fetch','-q','origin','main:refs/remotes/origin/main')
require(sha(mainfile(NAME))==NEW,'Source mirror verification failed')
write('public_and_source_verified',source_sha256=NEW,native_after=live())
