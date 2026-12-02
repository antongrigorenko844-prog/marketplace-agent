"""Read-only exact status audit for one owner-requested Bosch DQ200 SKU.
No products are created/edited and no stock is altered.
"""
import sys,os,json,re,datetime,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from openpyxl import load_workbook
SKU='0am325025x'; OFFER=SKU
OUT=ROOT/'data/leoparts_bosch_revive_audit_20261202.json'
DATA={'sku':SKU,'scope':'one exact SKU only','read_only':True,'writes':0,'checked_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'channels':{},'sources':{}}
def save():
    OUT.write_text(json.dumps(DATA,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf8')
    print('BOSCH_REVIVE',json.dumps(DATA,ensure_ascii=False,default=str)[:14000],flush=True)
def guard(name, fn):
    try:DATA['channels'][name]=fn()
    except Exception as e:DATA['channels'][name]={'error_type':type(e).__name__,'error':str(e)[:300]}
    save()
def quantity_files():
    out={}
    for path in ['data/ozon_catalog.xlsx','data/master_control.xlsx','data/wb_catalog.xlsx','data/avito_catalog.xlsx','data/market_catalog.xlsx']:
        f=ROOT/path
        if not f.exists():continue
        wb=load_workbook(f,read_only=True,data_only=True)
        try:
            rows=[]
            for sheet in wb:
                for ri,row in enumerate(sheet.iter_rows(values_only=True),start=1):
                    if row and str(row[0] or '').strip().lower()==SKU:
                        h=[str(v or '') for v in next(sheet.iter_rows(values_only=True))]
                        rows.append({'sheet':sheet.title,'row_number':ri,'cells':[{'column':i+1,'header':h[i] if i<len(h) else '', 'value':v} for i,v in enumerate(row) if v is not None][:40]})
            out[path]=rows
        finally:wb.close()
    try:
        o=json.loads((ROOT/'data/ozon_stocks.json').read_text())
        out['data/ozon_stocks.json']={'value':o.get(SKU)}
    except Exception as e:out['data/ozon_stocks.json']={'error':str(e)[:100]}
    try:
        a=json.loads((ROOT/'data/avito_stock_state.json').read_text())
        out['data/avito_stock_state.json']={'source_target':a.get('source_targets',{}).get(SKU)}
    except Exception as e:out['data/avito_stock_state.json']={'error':str(e)[:100]}
    return out
def ozon():
    import ozon_client as oz
    x=[p for p in oz.get_product_info_list([SKU]) if p.get('offer_id')==SKU]
    y=[p for p in oz.get_product_names([SKU]) if p.get('offer_id')==SKU]
    v=[p for p in oz.get_prices_and_stocks([SKU]) if p.get('offer_id')==SKU]
    if len(x)!=1 or len(y)!=1:raise ValueError('Ozon identity not exact')
    c=x[0];a=y[0]
    out={'sku':c.get('sku'),'product_id':c.get('id'),'name':a.get('name'),'status':c.get('statuses'),'archived':c.get('archived'),'errors':c.get('errors'),
         'images_count':len((a.get('images') or []))+(1 if a.get('primary_image') else 0),'price':c.get('price'),'price_info':(v[0].get('price') if len(v)==1 else None)}
    try:
        stocks=[p for p in oz.get_stocks([SKU]) if p.get('offer_id')==SKU]
        out['stock_by_warehouse']=stocks
    except Exception as e:out['stock_error']=str(e)[:280]
    return out
def wb():
    import wb_client as wb
    cards=[c for c in wb.list_cards() if str(c.get('vendorCode') or '').strip()==SKU]
    out={'card_count':len(cards)}
    if cards:
        out['cards']=[{'nmID':c.get('nmID'),'title':c.get('title'),'deleted':c.get('isDeleted'),'photos':len(c.get('photos') or []),'barcodes':[str(v) for z in c.get('sizes',[]) for v in z.get('skus',[])], 'stock_sizes':[{k:z.get(k) for k in ('chrtID','techSize','wbSize')} for z in c.get('sizes',[])]} for c in cards]
    try:
        ids={c.get('nmID') for c in cards}
        out['price_rows']=[p for p in wb.get_prices() if p.get('nmID') in ids]
    except Exception as e:out['price_error']=str(e)[:200]
    try:
        wh=wb.get_warehouses()
        out['warehouses']=[{k:z.get(k) for k in ('id','name','isDeleting','isDelivery')} for z in wh] if isinstance(wh,list) else str(wh)[:200]
        out['stock']=[]
        for w in wh[:3] if isinstance(wh,list) else []:
            wid=w.get('id');p=wb._request('POST',wb.config.wb_marketplace_base,f'/api/v3/stocks/{wid}',{'skus':[str(v) for c in cards for z in c.get('sizes',[]) for v in z.get('skus',[])]},retries=1)
            out['stock'].append({'warehouse':wid,'reply':p})
    except Exception as e:out['stock_error']=str(e)[:250]
    return out
def market():
    import yandex_market_client as ym
    from market_content import read_rows
    biz=ym.get_business_id()
    rows=read_rows(biz,'offer-mappings',[SKU]);cards=read_rows(biz,'offer-cards',[SKU])
    a=[x for x in rows if (x.get('offer') or {}).get('offerId')==SKU]
    b=[x for x in cards if x.get('offerId')==SKU]
    out={'business':biz,'mapping_count':len(a),'card_count':len(b)}
    if a:
        x=a[0]['offer'];out['offer']={k:x.get(k) for k in ('offerId','name','archived','pictures','basicPrice','purchasePrice','available','disabled','contentStatus')}
        out['mapping']=(a[0].get('mapping') or {})
    if b:
        out['card']={k:b[0].get(k) for k in ('offerId','status','errors','groupId','mapping','contentRating')}
    try:
        status,reply=ym._request('POST',f'/v2/campaigns/{ym._creds()[1]}/offers',json_body={'offerIds':[SKU]},retries=1)
        out['campaign_offers']={'http':status,'matching':[x for x in (reply.get('result') or {}).get('offers',[]) if x.get('offerId')==SKU]}
    except Exception as e:out['campaign_error']=str(e)[:220]
    try:
        status,reply=ym._request('POST',f'/v2/campaigns/{ym._creds()[1]}/offers/stocks',json_body={'offerIds':[SKU]},retries=1)
        out['stock']={'http':status,'body':reply if status==200 else str(reply)[:300]}
    except Exception as e:out['stock_error']=str(e)[:220]
    return out
def avito():
    import avito_client as av
    ident=8252041186
    out={'expected_listing_id':ident}
    try:
        all_items=av.list_all_items(max_pages=12,per_page=100)
        selected=[{k:x.get(k) for k in ('id','status','title','price','url','is_available','quantity','external_id')} for x in all_items if str(x.get('id'))==str(ident) or SKU in str(x).lower()]
        out['matched_ads']=selected[:15]
        out['total_scanned']=len(all_items)
    except Exception as e:out['list_error']=str(e)[:280]
    try:out['stock']=av.get_stock_info([ident])
    except Exception as e:out['stock_error']=str(e)[:280]
    try:
        import avito_stock_client
        c=avito_stock_client.StockClient()
        link=c.link_issues()
        out['stock_link_issues']=str(link)[:600]
    except Exception as e:out['stock_link_error']=str(e)[:220]
    return out
def tilda():
    import requests
    links=json.loads((ROOT/'data/site_links.json').read_text())
    url=links.get(SKU)
    out={'url':url}
    if not url:return out
    try:
        r=requests.get(url,headers={'User-Agent':'Mozilla/5.0'},timeout=25)
        s=r.text
        out.update(http=r.status_code,len_html=len(s),has_bosch=bool(re.search(r'bosch|бош|соленоид',s,re.I)),has_buy=('t-store' in s or 'js-store' in s or 't-store__prod' in s),
                   has_unavailable=bool(re.search(r'нет в наличии|нет на складе|sold out|out of stock',s,re.I)),
                   product_id_present='353312992873' in s)
    except Exception as e:out['error']=str(e)[:230]
    return out
if __name__=='__main__':
    DATA['sources']=quantity_files();save()
    for name,fn in [('ozon',ozon),('wb',wb),('market',market),('avito',avito),('tilda',tilda)]:guard(name,fn)
    DATA['finished_at_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();save()
