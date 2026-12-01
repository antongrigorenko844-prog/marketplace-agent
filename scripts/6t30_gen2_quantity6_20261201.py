"""Owner-requested Gen2 six-solenoid correction: exact SKU only.
Preserve the approved original six product pixels; exclude the separate blue valve.
No price, stock, variant/category changes, or other SKU writes.
"""
import copy,hashlib,io,json,os,re,sys,time,subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from openpyxl import load_workbook
from PIL import Image,ImageOps,ImageChops,ImageStat
import numpy as np,requests
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));os.chdir(ROOT)
import content_pipeline as p
import content_manifest as cm
import content_master_sync as ms
import content_sync as cs
import ozon_client as oz
import ozon_description_guard as og
import wb_client as wb
import yandex_market_client as ym
import avito_client as av
import avito_feed as af
from market_content import read_rows,grouped
from photo_host import upload_file
SKU='6t30-solenoids-gen2'; OZID='7089359257'; WBID='2338952761'; UID='607233388413'
REPO='antongrigorenko844-prog/marketplace-agent'
SOURCE=ROOT/'assets/product-intake-v2/leoparts-five-20261123/6t30-solenoids-gen2_1.png'
OLD_SHA='4b7c231bfb871186aabfb8042c73dd44780345e0f6312324c2b30f09cd5bdaeb'
OLD_URL='https://github.com/'+REPO+'/releases/download/product-photos/6t30-solenoids-gen2_1.png'
COVER=ROOT/'photos'/SKU/(SKU+'_1.png')
ASSET='6t30-solenoids-gen2-six-20261201.png'
OUT=ROOT/'data/6t30_gen2_quantity6_result_20261201.json'
TILDA_PATCH=ROOT/'data/6t30_gen2_tilda_editor_patch_20261201.json'
MAN=ROOT/'data/content_manifest.json'
INTAKE=ROOT/'data/product_intake_v2/requests/leoparts-five-20261123.json'
TITLE='Комплект из 6 соленоидов АКПП 6T30/6T40/6T45/6T50 Gen2'
SHORT='Соленоиды АКПП 6T30 6T40 6T45 6T50 Gen2, 6 шт'
COMP='Соленоиды АКПП 6T30/6T40/6T45/6T50 второго поколения (Gen2) — 6 шт.'
Q='Комплектация: 6 соленоидов. Гидроблок и электронная плата не входят.'
REPORT={'sku':SKU,'quantity':6,'owner_approved':True,'started_utc':p.stamp(),'channels':{},'source_files':{},'price_writes':0,'stock_writes':0,'other_sku_writes':0,'photo_method':'retain original six valve pixels; remove separately pictured blue valve; no generated replacement product markings'}
URL=None; REF=None; ORIGINAL=None; TEXT=None
def req(ok,msg):
    if not ok: raise RuntimeError(msg)
def one(rows,label):
    req(len(rows)==1,'Nonunique '+label+': '+str(len(rows)));return rows[0]
def sha(b):return hashlib.sha256(b).hexdigest()
def save(paths=()):
    p.write_json(OUT,REPORT);p.checkpoint([OUT,*paths],live=True)
def norm(u):return cm.normalize_url(u)
def fix(s):
    if not isinstance(s,str):return s
    s=re.sub(r'(?<![\w\d])7(?=\s*(?:шт(?:\.|\b)|штук\b|соленоид\w*|клапан\w*))','6',s,flags=re.I)
    s=re.sub(r'\bсемь(?=\s+(?:соленоид\w*|клапан\w*|штук\b))','шесть',s,flags=re.I)
    s=re.sub(r'\bсеми(?=\s+(?:соленоид\w*|клапан\w*))','шести',s,flags=re.I)
    return s
def recurse(v):
    if isinstance(v,str):
        if norm(v)==norm(OLD_URL):return URL
        return fix(v)
    if isinstance(v,list):return [recurse(x) for x in v]
    if isinstance(v,dict):return {k:recurse(x) for k,x in v.items()}
    return v
def desc(s):
    s=fix(s or '')
    s=re.sub(r'Комплектация:\s*[^.\n]+(?:\.)?',Q,s,count=1,flags=re.I)
    if Q not in s:s=s.strip()+'\n\n'+Q
    s=s.replace('Комплект соленоидов гидроблока','Комплект 6 соленоидов гидроблока',1)
    return s
def make_cover():
    global ORIGINAL,REF,URL
    raw=SOURCE.read_bytes();req(sha(raw)==OLD_SHA,'Approved Gen2 original bytes changed')
    ORIGINAL=Image.open(io.BytesIO(raw)).convert('RGB');req(ORIGINAL.size==(1254,1254),'Original dimensions changed')
    a=np.array(ORIGINAL);b=a.copy()
    x0,x1,y0,y1=18,1236,480,1052
    src0,src1,shift=18,1041,97
    part=a[y0:y1,src0:src1].copy();left=a[y0:y1,18:54];right=a[y0:y1,1208:1236]
    for x in range(x0,src0+shift):
        i=(x-x0)%(2*left.shape[1]);i=min(i,2*left.shape[1]-1-i);b[y0:y1,x]=left[:,i]
    b[y0:y1,src0+shift:src1+shift]=part
    for x in range(src1+shift,x1):
        i=(x-(src1+shift))%(2*right.shape[1]);i=min(i,2*right.shape[1]-1-i);b[y0:y1,x]=right[:,i]
    for y in range(y0,y1):
        f=min(1,(y-y0)/35,(y1-1-y)/50)
        b[y,x0:x1]=np.round(b[y,x0:x1]*f+a[y,x0:x1]*(1-f)).astype('uint8')
    req(np.array_equal(b[530:950,src0+shift:src1+shift],a[530:950,src0:src1]),'Product pixels not preserved')
    req(np.array_equal(a[:480],b[:480]) and np.array_equal(a[1052:],b[1052:]),'Text/border changed')
    REF=Image.fromarray(b);COVER.parent.mkdir(parents=True,exist_ok=True);REF.save(COVER)
    p.current_main()
    URL=upload_file(str(COVER),filename=ASSET)
    for _ in range(4):
        try:
            r=requests.get(URL,timeout=35)
            if r.ok and sha(r.content)==sha(COVER.read_bytes()):break
        except requests.RequestException:pass
        time.sleep(4)
    else:raise RuntimeError('New image release download not verified')
    REPORT.update(source_original_sha256=OLD_SHA,cover_sha256=sha(COVER.read_bytes()),cover_url=URL,cover_dimensions=list(REF.size),image_verified=True)
def source_changes():
    global TEXT
    before=json.loads(MAN.read_text());m=copy.deepcopy(before);row=m['products'][SKU]
    TEXT={ch:{'description':desc(row['text'][ch]['description'])} for ch in ('ozon','wb','market','avito','tilda')}
    for ch in ('market','tilda'):TEXT[ch]['title']=TITLE
    for ch in ('wb','avito'):TEXT[ch]['title']=SHORT
    TEXT['ozon']['composition']=COMP
    row['text']=TEXT
    row.setdefault('ids',{}).update(wb=int(WBID),tilda=UID)
    row['wb_characteristics']=[{'id':378533,'value':[COMP]}]
    row['market_parameters']={'category':71380208,'allowed_previous_categories':[71380208],'set':[{'parameterId':14805583,'value':'6','unitId':6145205},{'parameterId':7351754,'value':COMP}],'remove':[]}
    # Only existing gallery pins are replaced here. Live gallery pins are
    # introduced after exact live gallery verification below.
    if 'sources' in row:row['sources']=recurse(row['sources'])
    row['note']='01.12.2026: владелец подтвердил комплект 6 соленоидов Gen2. Не включать синий отдельный клапан. Gen1 не менять.'
    test=copy.deepcopy(m);test['products'][SKU]=before['products'][SKU];req(test==before,'Non-target manifest changes')
    p.write_json(MAN,m);cm.load()
    changed=[MAN,COVER,ROOT/'data/photo_upload_cache.json']
    upd=ROOT/'data/content_updates.json';u=json.loads(upd.read_text());u[SKU]={'description':TEXT['ozon']['description'],'composition':COMP,'wb_composition':COMP,'wb_title':SHORT,'wb_description':TEXT['wb']['description'],'market_title':TITLE,'source':'01.12.2026 owner confirmed six solenoids Gen2'}
    p.write_json(upd,u);changed.append(upd)
    from content_updates import load
    load.cache_clear();load()
    it=json.loads(INTAKE.read_text());x=one([x for x in it['items'] if x['sku']==SKU],'Gen2 intake')
    x.update(title=TITLE,wb_title=SHORT,description=TEXT['ozon']['description'])
    req(len(x['media'])==1 and x['media'][0]['sha256']==OLD_SHA,'Unexpected Gen2 intake source')
    x['media'][0].update(url=URL,sha256=REPORT['cover_sha256'],filename=ASSET,approved=True)
    x['owner_notes']='01.12.2026: исправлено по подтверждению владельца: 6 соленоидов Gen2. Оставлены пиксели исходных шести деталей.'
    p.write_json(INTAKE,it);changed.append(INTAKE)
    for fn,(sheet,dcol,ch) in ms.BOOKS.items():
        path=ROOT/fn
        if not path.exists():continue
        try:
            raw=path.read_bytes();book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
            try:
                ws=book[sheet] if sheet else book.active
                hits=[r for r in ws.iter_rows(min_row=2) if str(r[0].value or '').strip()==SKU]
                if not hits:REPORT['source_files'][fn]={'status':'not_present'};continue
                r=one(hits,'exact workbook SKU');edits={};name=ws.title
                for c in r:
                    if not hasattr(c,'column') or c.data_type=='f' or not isinstance(c.value,str):continue
                    h=str(ws.cell(1,c.column).value or '').lower()
                    v=c.value
                    if c.column==dcol:v=TEXT['ozon' if ch=='master' else ch]['description']
                    elif 'название' in h or 'наименование' in h:v=SHORT if ch=='wb' or 'wb' in h else TITLE
                    elif any(t in h for t in ('комплектация','комплектность','характеристик','состав')):v=fix(v)
                    elif 'фото' in h and OLD_URL in v:v=re.sub(re.escape(OLD_URL)+r'(?:\?[^|\n ]*)?',URL,v)
                    if v!=c.value:edits[c.coordinate]=v
            finally:book.close()
            if edits:path.write_bytes(ms.patch_cells(raw,name,edits));changed.append(path)
            REPORT['source_files'][fn]={'status':'verified','changed_cells':list(edits)}
        except Exception as e:REPORT['source_files'][fn]={'status':'blocked','error':str(e)[:250]}
    REPORT['source_files']['manifest']={'status':'verified','exact_sku_only':True}
    REPORT['source_files']['intake']={'status':'verified'}
    save(changed)
def image_score(url,ref):
    if norm(url)==norm(URL):return 0.0 if ref is REF else 999.0
    if norm(url)==norm(OLD_URL):return 0.0 if ref is ORIGINAL else 999.0
    r=requests.get(url,params={'audit':time.time_ns()},timeout=30);r.raise_for_status()
    live=Image.open(io.BytesIO(r.content)).convert('RGB')
    sz=(220,220)
    actual=live.resize(sz,Image.Resampling.LANCZOS)
    models=[ref.resize(live.size,Image.Resampling.LANCZOS),
        ImageOps.pad(ref,live.size,Image.Resampling.LANCZOS,color='white'),
        ImageOps.pad(ref,live.size,Image.Resampling.LANCZOS,color='black'),
        ImageOps.fit(ref,live.size,Image.Resampling.LANCZOS)]
    return min(sum(ImageStat.Stat(ImageChops.difference(actual,m.resize(sz,Image.Resampling.LANCZOS))).mean)/3 for m in models)
def matches_new(u):
    try:return image_score(u,REF)<12 and (norm(u)==norm(URL) or image_score(u,REF)+2<image_score(u,ORIGINAL))
    except Exception:return False
def new_gallery(g):
    req(isinstance(g,list) and all(isinstance(x,str) and x.startswith('https://') for x in g),'Unrecognized gallery')
    if not g:return [URL]
    # Replace only the first known approved old/new cover; preserve other photos.
    # If first image is unrelated, stop rather than discard newer designer work.
    req(matches_new(g[0]) or image_score(g[0],ORIGINAL)<15,'Current cover differs from inspected original')
    return [URL]+[x for x in g[1:] if norm(x) not in (norm(OLD_URL),norm(URL))]
def oz_read():
    c=one([x for x in oz.get_product_names([SKU]) if x.get('offer_id')==SKU],'Ozon exact SKU')
    req(str(c.get('id') or c.get('product_id'))==OZID,'Ozon identity drift')
    req(c.get('type_id')==970984897 and c.get('description_category_id')==17028756,'Ozon category drift')
    return c
def values(c,aid):
    a=[x for x in c.get('attributes',[]) if x['id']==aid and x.get('complex_id',0)==0]
    req(len(a)<=1,'Duplicate Ozon attribute '+str(aid))
    return [str(v.get('value')) for v in a[0].get('values',[])] if a else []
def ozon():
    b=oz_read();g=cs.ozon_gallery(b) if b.get('primary_image') else []
    result={'status':'pending','product_id':OZID,'old_title':b.get('name'),'old_pack_quantity':values(b,8513),'old_gallery':g}
    want={4191:TEXT['ozon']['description'],4384:COMP,8513:'6',4180:TITLE}
    defs={int(x['id']) for x in oz.get_category_attributes(17028756,970984897)}
    req(set(want)<=defs|{a['id'] for a in b.get('attributes',[])},'Unexpected attribute definition')
    req(values(b,8513) in ([],['7'],['6']),'Unexpected existing package quantity')
    for a in b.get('attributes',[]):
        if a['id']==11254 and len(a.get('values',[]))==1:
            raw=a['values'][0].get('value','')
            if raw and (fix(raw)!=raw or OLD_URL in raw):
                obj=json.loads(raw);want[11254]=json.dumps(recurse(obj),ensure_ascii=False,separators=(',',':'))
    attrs=[{'id':k,'complex_id':0,'values':[{'value':v,'dictionary_value_id':0}]} for k,v in want.items() if values(b,k)!=[v]]
    def protect(c):
        fields={k:c.get(k) for k in ('id','offer_id','sku','description_category_id','type_id','height','depth','width','weight','barcode','barcodes','model_info','color_image','pdf_list')}
        return fields,[a for a in og.attributes(c) if a['id'] not in want],c.get('complex_attributes')
    if attrs:
        p.current_main()
        r=oz._post('/v1/product/attributes/update',{'items':[{'offer_id':SKU,'attributes':attrs}]},retries=1)
        req(r and not r.get('error'),'Ozon content rejected')
        result['content_task_id']=r.get('task_id') or (r.get('result') or {}).get('task_id')
    result['content_submitted']=True
    try:
        desired=new_gallery(g)
        if not (g and len(g)==len(desired) and matches_new(g[0])):
            p.current_main();r=oz._post('/v2/product/pictures/import',{'items':[{'offer_id':SKU,'images':desired}]},retries=1)
            req(r and not r.get('error'),'Ozon photo rejected')
            result['photo_task_id']=r.get('task_id') or (r.get('result') or {}).get('task_id')
        result['photo_submitted']=True
    except Exception as e:result['photo_error']=str(e)[:300];desired=None
    for _ in range(8):
        time.sleep(5);a=oz_read()
        result.update(title=a.get('name'),quantity=values(a,8513),description_verified=values(a,4191)==[want[4191]],composition_verified=values(a,4384)==[COMP],name_verified='6 соленоидов' in str(a.get('name','')) and fix(a.get('name'))==a.get('name'),protected_unchanged=protect(b)==protect(a))
        ag=cs.ozon_gallery(a) if a.get('primary_image') else []
        result['photo_verified']=bool(desired and len(ag)==len(desired) and matches_new(ag[0]))
        result['gallery_count']=len(ag)
        if all(result[k] for k in ('description_verified','composition_verified','name_verified','protected_unchanged','photo_verified')) and result['quantity']==['6']:
            result['status']='verified' if len(ag)==1 else 'verified_primary_secondary_unreviewed';result['pin_gallery']=desired;return result
    result['status']='submitted_pending_readback';return result
def wildberries():
    b=p.read_wb_exact(SKU,WBID);req(b.get('subjectID')==7807,'WB category drift')
    defs={d.get('charcID'):str(d.get('name') or '') for d in wb.get_subject_characteristics(7807)}
    req('комплект' in defs.get(378533,'').lower(),'WB composition definition changed')
    chars=copy.deepcopy(b.get('characteristics',[]));matches=[x for x in chars if x['id']==378533]
    req(len(matches)<=1,'Duplicate WB composition')
    if matches:matches[0]['value']=[COMP]
    else:chars.append({'id':378533,'value':[COMP]})
    for a in chars:
        name=defs.get(a['id'],'').lower()
        if re.search(r'количество.*(?:упаковк|комплект)|комплект.*количество',name):
            def count(v):
                if type(v) in (int,float) and v==7:return type(v)(6)
                if v=='7':return '6'
                if isinstance(v,list):return [count(x) for x in v]
                return fix(v)
            a['value']=count(a.get('value'))
        elif a['id']!=378533:a['value']=recurse(a.get('value'))
    payload={k:copy.deepcopy(b[k]) for k in ['nmID','vendorCode','brand','title','description','dimensions','characteristics','sizes']}
    payload.update(title=SHORT,description=TEXT['wb']['description'],characteristics=chars,kizMarked=b.get('kizMarked',False))
    payload['sizes']=[{k:v for k,v in x.items() if k in {'chrtID','techSize','wbSize','skus'}} for x in payload['sizes']]
    p.current_main();reply=wb._request('POST',wb.config.wb_content_base,'/content/v2/cards/update',[payload],retries=1)
    req(isinstance(reply,dict) and not reply.get('error'),'WB rejected content')
    result={'status':'submitted_pending_readback','nmID':WBID,'content_submitted':True}
    g=cs.wb_gallery(b)
    try:
        desired=new_gallery(g)
        if not (g and matches_new(g[0])):
            p.current_main()
            if len(g)<=1:
                reply=wb.update_media(int(WBID),[URL],retries=1)
                req(not reply.get('error'),'WB media rejected')
            else:
                buf=io.BytesIO();ImageOps.pad(REF,(900,1200),Image.Resampling.LANCZOS,color='white').save(buf,'JPEG',quality=97,subsampling=0)
                r=requests.post('https://content-api.wildberries.ru/content/v3/media/file',headers={'Authorization':os.environ['WB_API_TOKEN'],'X-Nm-Id':WBID,'X-Photo-Number':'1'},files={'uploadfile':('cover.jpg',buf.getvalue(),'image/jpeg')},timeout=90)
                r.raise_for_status();req(not r.json().get('error'),'WB media rejected')
        result['photo_submitted']=True
    except Exception as e:result['photo_error']=str(e)[:300];desired=None
    for _ in range(8):
        time.sleep(5);a=p.read_wb_exact(SKU,WBID);ag=cs.wb_gallery(a)
        result.update(title=a.get('title'),title_verified=a.get('title')==SHORT,description_verified=a.get('description')==TEXT['wb']['description'],composition_verified=any(x['id']==378533 and x['value']==[COMP] for x in a.get('characteristics',[])),photo_verified=bool(desired and len(ag)==len(desired) and matches_new(ag[0])),gallery_count=len(ag),protected_unchanged=all(b.get(k)==a.get(k) for k in ('nmID','vendorCode','brand','subjectID','dimensions','sizes','video','kizMarked')))
        if all(result[k] for k in ('title_verified','description_verified','composition_verified','photo_verified','protected_unchanged')):
            result['status']='verified' if len(ag)==1 else 'verified_primary_secondary_unreviewed';result['pin_gallery']=desired;return result
    return result
def market():
    biz=ym.get_business_id()
    def read():
        b=one([x['offer'] for x in read_rows(biz,'offer-mappings',[SKU]) if x['offer']['offerId']==SKU],'Market exact offer')
        c=one([x for x in read_rows(biz,'offer-cards',[SKU]) if x['offerId']==SKU],'Market exact card')
        req(c['mapping']['marketCategoryId']==71380208,'Market category drift')
        return b,c
    b,c=read();old=copy.deepcopy(c.get('parameterValues',[]))
    params=[recurse(x) for x in old if x['parameterId'] not in (14805583,7351754)]
    params.extend([{'parameterId':14805583,'value':'6','unitId':6145205},{'parameterId':7351754,'value':COMP}])
    text={'title':TITLE,'description':TEXT['market']['description']}
    result={'status':'submitted_pending_readback','old_gallery':b.get('pictures',[])}
    try:desired=new_gallery(b.get('pictures') or [])
    except Exception as e:desired=None;result['photo_error']=str(e)[:300]
    payload=cm.market_offer_payload(b,c,pictures=desired,text=text)
    payload['offer']['parameterValues']=params;payload['offer']['marketCategoryId']=71380208
    p.current_main();code,reply=ym._request('POST',f'/v2/businesses/{biz}/offer-mappings/update',json_body={'offerMappings':[payload]},retries=1)
    req(code==200 and reply.get('status')=='OK' and not any(x.get('errors') for x in reply.get('results',[])),'Market content rejected: '+str(reply)[:300])
    result.update(content_submitted=True,photo_submitted=desired is not None)
    for _ in range(8):
        time.sleep(5);a,z=read()
        result.update(title=a.get('name'),title_verified=a.get('name')==TITLE,description_verified=a.get('description')==text['description'],quantity=next((x.get('value') for x in z.get('parameterValues',[]) if x['parameterId']==14805583),None),composition_verified=any(x['parameterId']==7351754 and x.get('value')==COMP for x in z.get('parameterValues',[])),photo_verified=bool(desired and list(map(norm,a.get('pictures',[])))==list(map(norm,desired))),protected_unchanged=all(b.get(k)==a.get(k) for k in ('offerId','basicPrice','purchasePrice','vendor','vendorCode','barcodes','params','videos','weightDimensions','mediaFiles')) and c['mapping']==z['mapping'])
        if all(result[k] for k in ('title_verified','description_verified','composition_verified','photo_verified','protected_unchanged')) and str(result['quantity'])=='6':
            result['status']='verified' if len(desired)==1 else 'verified_primary_secondary_unreviewed';result['pin_gallery']=desired;return result
    return result
def tilda():
    from scripts.leoparts_direct_operation_nov21 import site_records
    import tilda_feed as tf
    r=one([v for v in site_records().values() if v.get('sku')==SKU or v.get('externalid')==SKU],'Tilda Gen2')
    req(str(r['uid'])==UID and r.get('externalid')==SKU,'Tilda identity mismatch')
    g=r.get('gallery') or []
    if isinstance(g,str):g=json.loads(g)
    urls=[v if isinstance(v,str) else next((v.get(k) for k in ('img','url','original','src','large') if isinstance(v.get(k),str) and v[k].startswith('http')),None) for v in g]
    desired=new_gallery(urls)
    patch={'sku':SKU,'uid':UID,'external_id':SKU,'title':TITLE,'text':TEXT['tilda']['description'],'descr':tf._short_description(tf._clean_description(TEXT['tilda']['description'])),'before_title':r.get('title'),'before_gallery':urls,'desired_gallery':desired,'mode':'existing product editor; no CommerceML repeat (previous existing-card attempts did not update text/gallery); no price or stock changes'}
    p.write_json(TILDA_PATCH,patch)
    return {'status':'editor_required','uid':UID,'live_title':r.get('title'),'patch':str(TILDA_PATCH.relative_to(ROOT)),'desired_photo':URL,'public_verified':False}
def avito():
    stable='https://github.com/'+REPO+'/releases/download/product-photos/avito_feed.xlsx'
    def patch(raw):
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
        try:
            ws=book[af.SHEET_ADS];hits=[r for r in ws.iter_rows(min_row=af.FIRST_DATA_ROW) if str(r[af.COL_ID-1].value or '')==SKU]
            if not hits:return None,None
            row=one(hits,'Avito exact SKU row');aid=str(row[af.COL_AVITO_ID-1].value or '')
            req(aid.isdigit(),'Avito existing ID not mapped')
            g=[x.strip() for x in str(row[af.COL_IMAGE_URLS-1].value or '').splitlines() if x.strip()]
            want=new_gallery(g)
            edits={row[af.COL_TITLE-1].coordinate:SHORT,row[af.COL_DESCRIPTION-1].coordinate:TEXT['avito']['description'],row[af.COL_IMAGE_URLS-1].coordinate:'\n'.join(want)}
            name=ws.title
        finally:book.close()
        return ms.patch_cells(raw,name,edits),aid
    r=requests.get(stable,params={'audit':time.time_ns()},timeout=45);r.raise_for_status();raw=r.content
    new,aid=patch(raw)
    if new is None:
        items=av.list_all_items(statuses=['active'])
        matches=[{'id':x.get('id'),'title':x.get('title')} for x in items if re.search(r'6[tт]30',str(x.get('title','')),re.I) and re.search(r'gen\s*2|2\s*поколен|второе поколен',str(x.get('title','')),re.I) and 'соленоид' in str(x.get('title','')).lower()]
        return {'status':'no_exact_feed_mapping','active_candidates':matches,'new_listing_created':False,'reason':'No existing exact Gen2 SKU in stable autoload; no guessed ID or new listing'}
    active=one([x for x in av.list_all_items(statuses=['active']) if str(x.get('id'))==aid],'Avito active target')
    req(re.search(r'6[tт]30',str(active.get('title','')),re.I) and re.search(r'gen\s*2|2\s*поколен|второе поколен',str(active.get('title','')),re.I),'Avito title identity mismatch')
    local=ROOT/'data/avito_feed.xlsx';lr=local.read_bytes();ln,laid=patch(lr);req(ln is not None and laid==aid,'Local exact feed mapping mismatch')
    h={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'}
    api='https://api.github.com/repos/'+REPO
    release=requests.get(api+'/releases/tags/product-photos',headers=h,timeout=35);release.raise_for_status();release=release.json()
    asset=one([x for x in release['assets'] if x['name']=='avito_feed.xlsx'],'Stable feed asset')
    p.current_main()
    check=requests.get(stable,params={'audit':time.time_ns()},timeout=45);check.raise_for_status();req(check.content==raw,'Stable feed drift')
    stage='avito_feed.stage_gen2six_'+sha(new)[:10]+'.xlsx';backup='avito_feed.backup_gen2six_'+str(asset['id'])+'.xlsx'
    upload=requests.post(release['upload_url'].split('{')[0],headers={**h,'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'},params={'name':stage},data=new,timeout=90);upload.raise_for_status();staged=upload.json()
    def rename(i,n):
        r=requests.patch(api+'/releases/assets/'+str(i),headers=h,json={'name':n},timeout=35);r.raise_for_status()
    old_renamed=False;new_renamed=False
    try:
        rename(asset['id'],backup);old_renamed=True;rename(staged['id'],'avito_feed.xlsx');new_renamed=True
        for delay in (0,4,8):
            if delay:time.sleep(delay)
            r=requests.get(stable,params={'audit':time.time_ns()},timeout=45)
            if r.ok and r.content==new:break
        else:raise RuntimeError('Stable feed readback failed')
    except Exception:
        if new_renamed:rename(staged['id'],stage+'.failed')
        if old_renamed:rename(asset['id'],'avito_feed.xlsx')
        raise
    req(local.read_bytes()==lr,'Local feed drift');local.write_bytes(ln)
    return {'status':'stable_feed_verified_not_listing','avito_id':aid,'backup_asset':backup,'new_feed_sha':sha(new),'public_verified':False}
def main():
    req(os.getenv('GITHUB_REF')=='refs/heads/main','Main only');req(not OUT.exists(),'Earlier operation receipt exists: read back first')
    p.current_main();make_cover();source_changes()
    tasks={'ozon':ozon,'wb':wildberries,'market':market,'avito':avito,'tilda':tilda}
    for ch in tasks:REPORT['channels'][ch]={'status':'intent_persisted'}
    save()
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures={pool.submit(f):ch for ch,f in tasks.items()}
        for fut in as_completed(futures):
            ch=futures[fut]
            try:REPORT['channels'][ch]=fut.result()
            except Exception as e:REPORT['channels'][ch]={'status':'blocked_or_uncertain','error':str(e)[:500]}
            # No concurrent commits while channel tasks are still executing.
            p.write_json(OUT,REPORT);print(ch,REPORT['channels'][ch]['status'],flush=True)
    manifest=json.loads(MAN.read_text());row=manifest['products'][SKU]
    for ch,r in REPORT['channels'].items():
        if r.get('pin_gallery'):row.setdefault('sources',{})[ch]=r['pin_gallery']
    p.write_json(MAN,manifest);cm.load()
    REPORT['finished_utc']=p.stamp()
    REPORT['status']='verified_all' if all(x.get('status')=='verified' for x in REPORT['channels'].values()) else 'partial_with_channel_status'
    save([MAN,TILDA_PATCH,ROOT/'data/avito_feed.xlsx'])
if __name__=='__main__':main()
