"""Owner approved restore six exact sleeve offers from 200 physical free sleeves."""
import os, sys, json, time, subprocess, io, copy, re
from pathlib import Path
from datetime import datetime,timezone
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import content_pipeline as p
from kits import load_bom
from stock_transaction import assert_stock_ready
from config import config
OUT=ROOT/'data/sleeve_restore_20261223.json'
S='0am325025D'
IDS={'0am325025u':8276593810,'0am325025z':8424998901,S:8349497611,'vtulki-shtokov-2sht':8349295933,'0am325091e-set':8345137262,'0am325091f-set':8415982473}
LEGACY={4125069388:S,4220729305:None,4445230063:None}
R={'owner_confirmed_physical_free_sleeves':200,'scope':list(IDS),'channels':{},'price_writes':0,'order_writes':0,'status':'preflight'}
def need(v,msg):
    if not v:raise RuntimeError(msg)
def save(paths=()):
    R['updated_utc']=datetime.now(timezone.utc).isoformat()
    p.write_json(OUT,R);p.checkpoint([OUT,*paths],live=True)
    print('SLEEVE_RESTORE',json.dumps({'status':R['status'],'quantities':R.get('quantities'),'channels':{k:v.get('status') for k,v in R['channels'].items()}},ensure_ascii=False),flush=True)
def source():
    assert_stock_ready(config.db_path)
    a=json.loads(Path('data/stock_quantity_adjust_result.json').read_text())
    need(a['sku']==S and a['quantity']==200 and a['state']=='warehouse_quantity_updated','Owner inventory adjustment not verified')
    op=ROOT/'data/ozon_catalog.xlsx';mp=ROOT/'data/master_control.xlsx';hp=ROOT/'sales_availability.py'
    books=[load_workbook(op),load_workbook(mp)];ss=[books[0].active,books[1]['Товары']]
    rows=[{str(r[0].value):r for r in sh.iter_rows(min_row=2) if r[0].value} for sh in ss]
    need(all(set(IDS)<=x.keys() for x in rows),'Source SKUs absent')
    q={k:int(r[7].value or 0) for k,r in rows[0].items() if isinstance(r[7].value,(int,float))}
    need(q[S]==200,'Sleeve stock changed following count')
    bom=load_bom('data/kits.xlsx',strict=True)
    recipes={k:v for k,v in bom.items() if any(c==S for c,n in v)}
    need(set(recipes)==set(IDS)-{S},'Unexpected sleeve recipe scope')
    quantities={S:200,**{k:min(q[c]//int(n) for c,n in v) for k,v in recipes.items()}}
    need(all(v>0 for v in quantities.values()),'A kit has no components')
    R['quantities']=quantities;R['component_stock']={c:q[c] for v in recipes.values() for c,n in v}
    for book,sh,rr,col,path in zip(books,ss,rows,[8,10],[op,mp]):
        for k,v in quantities.items():sh.cell(rr[k][0].row,col,v)
        book.save(path);book.close()
    from sales_availability import PAUSED_OFFER_IDS
    need(set(IDS)<=PAUSED_OFFER_IDS,'Temporary hold changed')
    old=hp.read_text();start=old.index('PAUSED_OFFER_IDS = frozenset(');end=old.index('\n\n\ndef quantity_for_sale',start)
    keep=sorted(set(PAUSED_OFFER_IDS)-set(IDS))
    hp.write_text(old[:start]+'PAUSED_OFFER_IDS = frozenset('+repr(set(keep)) +')'+old[end:])
    R['remaining_holds']=keep;R['status']='source_and_hold_restored';save([op,mp,hp])
    return quantities
def channel(name,fn):
    d={};R['channels'][name]=d
    try:fn(d)
    except Exception as e:d.update(status='blocked_or_unverified',error_type=type(e).__name__,error=str(e)[:300])
    save()
def ozon(d):
    import ozon_client as oz
    products=oz.get_product_info_list(list(Q))
    eligible={x['offer_id'] for x in products if x.get('offer_id') in Q and not x.get('is_archived') and (x.get('statuses') or {}).get('moderate_status')=='approved'}
    d['eligible']=sorted(eligible);need(eligible==set(Q),'Existing Ozon card not approved or archived')
    def read():return {x['offer_id']:x.get('stocks',[]) for x in oz.get_stocks(list(Q)) if x.get('offer_id') in Q}
    d['before']=read();need(set(d['before'])==set(Q),'Ozon stock identities incomplete')
    d['status']='write_intent';save()
    send=[{'offer_id':k,'warehouse_id':int(os.environ['OZON_WAREHOUSE_ID']),'stock':v} for k,v in Q.items()]
    d['ack']=oz.update_stocks(send,retries=1)
    for _ in range(5):
        time.sleep(5);d['after']=read()
        d['verified']={k:sum(int(x.get('present') or 0)-int(x.get('reserved') or 0) for x in d['after'].get(k,[]) if x.get('type')=='fbs')==v for k,v in Q.items()}
        if all(d['verified'].values()):break
    d['status']='verified' if all(d['verified'].values()) else 'submitted_readback_partial'
def wb(d):
    import wb_client as w
    wanted={670854215:S,1949826486:'0am325091e-set',670925480:'0am325025z',670860803:'0am325025u',1949877502:'vtulki-shtokov-2sht',1949828986:'0am325091f-set'}
    mapping={}
    for c in w.list_cards():
        if c.get('vendorCode') not in Q:continue
        need(wanted.get(c.get('nmID'))==c.get('vendorCode'),'WB identity mismatch')
        sizes=c.get('sizes') or [];need(len(sizes)==1,'WB size count')
        cid=sizes[0].get('chrtID') or sizes[0].get('chrtId')
        need(cid,'WB no chrtID');mapping[int(cid)]=c['vendorCode']
    need(set(mapping.values())==set(Q),'WB exact cards incomplete')
    path='/api/v3/stocks/'+os.environ['WB_WAREHOUSE_ID']
    def read():
        x=w._request('POST',config.wb_marketplace_base,path,{'chrtIds':list(mapping)},retries=1)
        return {int(v.get('chrtId') or v.get('chrtID') or 0):v.get('amount') for v in x.get('stocks',[])}
    d['before']=read();d['status']='write_intent';save()
    w._request('PUT',config.wb_marketplace_base,path,{'stocks':[{'chrtId':i,'amount':Q[k]} for i,k in mapping.items()]},retries=1)
    for _ in range(5):
        time.sleep(4);a=read();d['after']={mapping[i]:a.get(i) for i in mapping}
        if d['after']==Q:break
    d['status']='verified' if d['after']==Q else 'submitted_readback_partial'
def market(d):
    import yandex_market_client as ym
    _,campaign=ym._creds()
    need(int(campaign)==141377963,'Market campaign drift')
    matched={o['sku'] for o in ym.get_all_offers() if o['sku'] in Q and not o['archived']}
    need(matched==set(Q),'Market offer scope changed')
    def read():
        code,resp=ym._request('POST',f'/v2/campaigns/{campaign}/offers/stocks',json_body={'offerIds':list(Q)},retries=1)
        need(code==200 and resp.get('status')=='OK','Market read failed')
        return {o['offerId']:o.get('stocks') or [] for w in (resp.get('result') or {}).get('warehouses',[]) for o in w.get('offers',[]) if o.get('offerId') in Q}
    d['before']=read();d['status']='write_intent';save()
    ok,failed=ym.update_stocks(Q,single_attempt=True);d.update(accepted_count=ok,failed_ids=list(failed))
    for _ in range(6):
        time.sleep(5);d['after']=read()
        d['verified']={k:any(x.get('count')==v and x.get('type') in ('FIT','AVAILABLE') for x in d['after'].get(k,[])) for k,v in Q.items()}
        if all(d['verified'].values()):break
    d['status']='verified' if all(d['verified'].values()) and not failed else 'submitted_readback_partial'
def avito(d):
    import avito_client as av
    from scripts import avito_boards_listing_20261127 as b
    from scripts.apply_dq200_prices_20261120 import gh,rename_asset
    account=av._request('GET','/core/v1/accounts/self')['id']
    allitems={i:av._request('GET',f'/core/v1/accounts/{account}/items/{i}/') for i in [*IDS.values(),*LEGACY]}
    d['before']={str(i):a.get('status') for i,a in allitems.items()}
    for k,i in IDS.items():need(allitems[i].get('status') not in ('not_found','another_user') and allitems[i].get('autoload_item_id') in (None,'',k),'Avito binding mismatch')
    # Reuse exact previous feed rows, not reconstructed listings or price changes.
    sources={}
    refs=subprocess.check_output(['git','log','--all','--format=%H','--','data/avito_feed.xlsx'],text=True).splitlines()
    for ref in refs:
        try:
            raw=subprocess.check_output(['git','show',ref+':data/avito_feed.xlsx'],stderr=subprocess.DEVNULL)
            w=load_workbook(io.BytesIO(raw),read_only=True);sh=w['Объявления']
            for row in sh.iter_rows(min_row=5,values_only=True):
                k=next((key for key,i in IDS.items() if str(row[3]).casefold()==key.casefold() or str(row[8])==str(i)),None)
                if k and k not in sources and row[8] in (None,'',IDS[k],str(IDS[k])):
                    vals=list(row);vals[3]=k;sources[k]=vals
            w.close()
            if set(sources)==set(IDS):break
        except Exception:pass
    d['historical_found']=list(sources)
    def patch(raw):
        w=load_workbook(io.BytesIO(raw));sh=w['Объявления'];existing={}
        for row in sh.iter_rows(min_row=5):
            k=row[3].value
            if k in IDS:
                need(k not in existing,'Duplicate canonical feed row')
                need(row[8].value in (None,'',IDS[k],str(IDS[k])),'Avito feed identity mismatch')
                existing[k]=row;row[5].value=None
        for k in set(IDS)-set(existing):
            need(k in sources,'Historical feed row missing: '+k)
            vals=list(sources[k]);need(vals[8] in (None,'',IDS[k],str(IDS[k])),'Historic ID mismatch')
            vals[5]=None;vals[8]=IDS[k];vals[6]=None;vals[7]=None
            sh.append(vals)
        for i in range(sh.max_row,4,-1):
            if str(sh.cell(i,4).value) in {'leoparts-hold-avito-'+str(x) for x in LEGACY}:sh.delete_rows(i)
        out=io.BytesIO();w.save(out);w.close();return out.getvalue()
    profile=b.profile();fp=b.account_config_fingerprint(profile)
    release=gh('GET','/releases/tags/product-photos').json();asset=b.release_asset(release,'avito_feed.xlsx');raw=b.exact_asset_bytes(asset)
    local=ROOT/'data/avito_feed.xlsx';local_new=patch(local.read_bytes());updated=patch(raw)
    protected={f['feed_url']:b.sha(b.public_bytes(f['feed_url'])) for f in profile['feeds_data'] if not f['feed_url'].endswith('/avito_feed.xlsx')}
    stage='avito_feed.sleeve_restore_20261223_'+b.sha(updated)[:16]+'.xlsx'
    b.upload_asset(release,stage,updated,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    latest=gh('GET','/releases/tags/product-photos').json();current=b.release_asset(latest,'avito_feed.xlsx');staged=b.release_asset(latest,stage)
    need(current['id']==asset['id'] and b.exact_asset_bytes(current)==raw,'Avito feed concurrent change')
    need(b.account_config_fingerprint(b.profile())==fp,'Avito profile changed')
    d['status']='feed_publication_intent';save()
    backup='avito_feed.before_sleeve_restore_20261223_'+str(asset['id'])+'.xlsx'
    rename_asset(asset['id'],backup)
    try:rename_asset(staged['id'],'avito_feed.xlsx')
    except Exception:
        rename_asset(asset['id'],'avito_feed.xlsx');raise
    latest=gh('GET','/releases/tags/product-photos').json();current=b.release_asset(latest,'avito_feed.xlsx')
    need(current['id']==staged['id'] and b.exact_asset_bytes(current)==updated,'Avito feed readback')
    need(b.account_config_fingerprint(b.profile())==fp and all(b.sha(b.public_bytes(u))==s for u,s in protected.items()),'Other feeds changed')
    local.write_bytes(local_new);d['feed_verified']=True;d['status']='feed_restored_waiting_import';save([local])
    # Update finite stock only for known existing active listings. Legacy kit length
    # unknown: cap by the minimum available kit, not a fabricated identity.
    quantities={i:Q[k] for k,i in IDS.items()}
    quantities.update({i:(Q[k] if k else min(Q['0am325025u'],Q['0am325025z'],Q['0am325091e-set'],Q['0am325091f-set'])) for i,k in LEGACY.items()})
    d['listings']={}
    for i,n in quantities.items():
        x=av._request('GET',f'/core/v1/accounts/{account}/items/{i}/');rec={'state':x.get('status'),'target':n};d['listings'][str(i)]=rec
        if rec['state']!='active':continue
        try:
            def read():
                rows=av._request('POST','/stock-management/1/info',json={'item_ids':[i],'strong_consistency':True},retries=1).get('stocks',[])
                need(len(rows)==1 and rows[0].get('item_id')==i,'Avito stock identity')
                return rows[0]
            rec['before']=read()
            if rec['before'].get('quantity')!=n or rec['before'].get('is_unlimited'):
                rec['attempted_write']=True;save()
                av._request('PUT','/stock-management/1/stocks',json={'stocks':[{'item_id':i,'quantity':n}]},retries=1)
            rec['after']=read();rec['verified']=rec['after'].get('quantity')==n and not rec['after'].get('is_out_of_stock')
        except Exception as e:rec['error']=type(e).__name__
    d['status']='verified' if all(v.get('verified') for v in d['listings'].values()) else 'feed_restored_waiting_import_or_partial'
def tilda(d):
    import tilda_commerceml as tc
    from scripts import apply_dq200_prices_20261120 as h
    from xml.sax.saxutils import escape
    h.TARGETS=Q;h.KEEP={}
    before=h.fetch_site_records()['targets']
    need(set(before)==set(Q),'Tilda products missing')
    items=[]
    for k,x in before.items():
        need(x.get('externalid')==k and x.get('sku')==k,'Tilda exact identity drift')
        items.append({'id':k,'title':x['title'],'price':None,'qty':Q[k]})
    stamp=datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    imp='<?xml version="1.0" encoding="UTF-8"?><КоммерческаяИнформация ВерсияСхемы="2.05" ДатаФормирования="'+stamp+'"><Каталог СодержитТолькоИзменения="true"><Ид>'+tc.CATALOG_ID+'</Ид><ИдКлассификатора>'+tc.CLASSIFIER_ID+'</ИдКлассификатора><Товары>'+''.join('<Товар><Ид>'+escape(x['id'])+'</Ид><Артикул>'+escape(x['id'])+'</Артикул><Наименование>'+escape(x['title'])+'</Наименование></Товар>' for x in items)+'</Товары></Каталог></КоммерческаяИнформация>'
    offers=tc.build_offers_xml(items).replace('СодержитТолькоИзменения="false"','СодержитТолькоИзменения="true"')
    need('<ЦенаЗаЕдиницу>' not in offers and '<Картинка>' not in imp,'Unrelated Tilda fields')
    d['before']={k:{j:x.get(j) for j in ('quantity','inv','price')} for k,x in before.items()}
    d['status']='write_intent';save()
    d['log']=tc.push(os.environ['TILDA_COMMERCEML_URL'],os.environ['TILDA_COMMERCEML_USER'],os.environ['TILDA_COMMERCEML_PASSWORD'],imp,offers)
    after=h.fetch_site_records()['targets']
    d['after']={k:{j:x.get(j) for j in ('quantity','inv','price')} for k,x in after.items()}
    d['status']='verified' if all(str(x.get('quantity'))==str(Q[k]) or str(x.get('inv'))==str(Q[k]) for k,x in after.items()) else 'accepted_pending_live_readback'
if __name__=='__main__':
    need(os.environ.get('GITHUB_REF')=='refs/heads/main' and os.environ.get('GITHUB_RUN_ATTEMPT')=='1','Main and first attempt only')
    p.current_main()
    R=json.loads(OUT.read_text())
    need(R['status']=='finished' and R['channels']['avito']['status']=='blocked_or_unverified' and 'Historical feed row missing' in R['channels']['avito']['error'],'Previous state mismatch')
    Q=R['quantities']
    # Read current quantities (never replay the physical adjustment).
    w=load_workbook('data/ozon_catalog.xlsx',read_only=True)
    q={str(r[0]):int(r[7] or 0) for r in w.active.iter_rows(min_row=2,values_only=True) if r[0] and isinstance(r[7],(int,float))};w.close()
    Q={k:q[k] for k in Q}
    R['status']='avito_retry';R['quantities']=Q
    channel('avito',avito)
    def read_market(d):
        import yandex_market_client as ym
        _,campaign=ym._creds()
        code,resp=ym._request('POST',f'/v2/campaigns/{campaign}/offers/stocks',json_body={'offerIds':list(Q)},retries=1)
        need(code==200 and resp.get('status')=='OK','Market read failed')
        d['after']={o['offerId']:o.get('stocks') or [] for w in (resp.get('result') or {}).get('warehouses',[]) for o in w.get('offers',[]) if o.get('offerId') in Q}
        d['verified']={k:any(x.get('count')==v and x.get('type') in ('FIT','AVAILABLE') for x in d['after'].get(k,[])) for k,v in Q.items()}
        d['status']='verified' if all(d['verified'].values()) else 'accepted_readback_partial'
    channel('market',read_market)
    R['status']='finished';save()
