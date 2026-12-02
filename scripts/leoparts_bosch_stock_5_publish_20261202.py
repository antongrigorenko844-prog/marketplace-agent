"""Apply owner confirmed five pieces to existing exact Bosch DQ200 listing.
Only stock APIs, never prices or card content. Shared physical stock = 5.
Each channel readback independently; unresolved channel clearly reported.
"""
import os, sys, json, datetime, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import ozon_client as oz
import wb_client as wb
import yandex_market_client as ym
SKU="0am325025x"
TARGET=5
OZ_PID=3262840663
OZ_SKU=3260518430
WB_NMID=1949823890
WB_BC="2059305748405"
WB_WAREHOUSE=1627258
MARKET_BIZ=194752944
MARKET_CAMPAIGN=141377963
OUT=ROOT/"data/leoparts_bosch_stock_5_publish_20261202.json"
R={"offer_id":SKU,"physical_stock_confirmed_by_owner":TARGET,"source":"LEOPARTS master/canonical + live seller APIs",
   "created_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"scope":"single exact SKU",
   "price_writes":0,"description_writes":0,"photo_writes":0,"other_sku_writes":0,
   "channels":{}}
def save():
    OUT.write_text(json.dumps(R,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf8")
    print("BOSCH_STOCK",json.dumps({"sku":SKU,"channels":{k:{"status":v.get("status"),"error":v.get("error")} for k,v in R["channels"].items()}},ensure_ascii=False),flush=True)
def one(rows):
    a=[r for r in rows if r.get("offer_id")==SKU]
    if len(a)!=1:raise RuntimeError("Exact SKU not unique: "+str(len(a)))
    return a[0]
def is_canonical_five():
    from openpyxl import load_workbook
    for fname,col in [("ozon_catalog.xlsx",8),("master_control.xlsx",10)]:
        w=load_workbook(ROOT/"data"/fname,read_only=True,data_only=True)
        try:
            sh=w["Товары"] if fname=="master_control.xlsx" and "Товары" in w.sheetnames else w.active
            a=[r for r in sh.iter_rows(min_row=2,values_only=True) if str(r[0] or "").strip()==SKU]
            if len(a)!=1 or a[0][col-1]!=TARGET:raise RuntimeError("Source stock not 5 in "+fname)
        finally:w.close()
def safe(name,fn):
    try:R["channels"][name]=fn()
    except Exception as e:R["channels"][name]={"status":"blocked_or_uncertain","error_type":type(e).__name__,"error":str(e)[:370]}
    save()
def ozon():
    d={"status":"preflight","target":TARGET,"writes":0}
    p=one(oz.get_product_info_list([SKU]))
    if int(p.get("sku") or 0)!=OZ_SKU or int(p.get("id") or 0)!=OZ_PID:
        raise RuntimeError("Ozon exact identity drift")
    if (p.get("statuses") or {}).get("moderate_status")!="approved" or p.get("is_archived") is True:
        raise RuntimeError("Ozon card not approved / archived")
    live=one(oz.get_stocks([SKU]))
    stocks=live.get("stocks") or []
    if not isinstance(stocks,list) or any(x.get("type") not in ("fbs","fbo") for x in stocks):
        raise RuntimeError("Unexpected Ozon stock type")
    if any(int(x.get("reserved") or 0)!=0 for x in stocks):raise RuntimeError("Reservations present; do not overwrite")
    before=sum(int(x.get("present") or 0) for x in stocks)
    fbo=sum(int(x.get("present") or 0) for x in stocks if x.get("type")=="fbo")
    desired=TARGET-fbo
    if desired<0:raise RuntimeError("FBO stock already greater than physical quantity")
    d.update(before_stock=stocks,stock_before_total=before,stock_fbo=fbo,target_fbs=desired)
    if before==TARGET:
        d["status"]="verified_already_five";d["verified_total"]=before;return d
    wid=os.getenv("OZON_WAREHOUSE_ID") or ""
    if not wid.isdigit() or int(wid)<=0:raise RuntimeError("OZON_WAREHOUSE_ID not set")
    d["warehouse_id"]=int(wid)
    R["channels"]["ozon"]=d;save()
    ack=oz.update_stocks([{"offer_id":SKU,"stock":desired,"warehouse_id":int(wid)}],retries=1)
    d["write_ack"]=ack;d["writes"]=1;d["status"]="submitted_pending_readback";R["channels"]["ozon"]=d;save()
    if not isinstance(ack,dict) or ack.get("error"):raise RuntimeError("Ozon API rejected stock write")
    for i in range(10):
        time.sleep(5)
        v=one(oz.get_stocks([SKU])).get("stocks") or []
        total=sum(int(x.get("present") or 0) for x in v)
        d.update(readback_attempt=i+1,after_stock=v,verified_total=total)
        if total==TARGET and sum(int(x.get("present") or 0) for x in v if x.get("type")=="fbo")==fbo:
            d["status"]="verified";return d
    return d
def wildberries():
    d={"status":"preflight","target":TARGET,"writes":0}
    cards=[x for x in wb.list_cards() if x.get("vendorCode")==SKU]
    if len(cards)!=1:raise RuntimeError("WB exact card count "+str(len(cards)))
    c=cards[0]
    if c.get("nmID")!=WB_NMID or c.get("isDeleted") is True:raise RuntimeError("WB identity or deletion changed")
    bcs=[str(b) for z in c.get("sizes") or [] for b in z.get("skus") or []]
    if bcs!=[WB_BC]:raise RuntimeError("WB barcode not exact")
    wh=[w.get("id") for w in wb.get_warehouses() if not w.get("isDeleting")]
    if wh!=[WB_WAREHOUSE]:raise RuntimeError("Unexpected WB warehouses")
    def read():
        r=wb._request("POST",wb.config.wb_marketplace_base,f"/api/v3/stocks/{WB_WAREHOUSE}",{"skus":[WB_BC]},retries=1)
        z=[x for x in r.get("stocks",[]) if str(x.get("sku"))==WB_BC]
        if len(z)!=1:return 0 if r.get("stocks")==[] else None
        return int(z[0].get("amount",0))
    before=read();d.update(nm_id=WB_NMID,warehouse=WB_WAREHOUSE,stock_before=before)
    if before is None:raise RuntimeError("WB stock read identity uncertain")
    if before==TARGET:d.update(status="verified_already_five",stock_after=before);return d
    R["channels"]["wb"]=d;save()
    ack=wb.update_stocks(str(WB_WAREHOUSE),[{"sku":WB_BC,"amount":TARGET}],retries=1)
    d.update(write_ack=ack,writes=1,status="submitted_pending_readback");R["channels"]["wb"]=d;save()
    if isinstance(ack,dict) and ack.get("error"):raise RuntimeError("WB rejected stock write")
    for i in range(12):
        time.sleep(3);a=read()
        d.update(readback_attempt=i+1,stock_after=a)
        if a==TARGET:
            d["status"]="verified";return d
    return d
def market():
    from market_content import read_rows
    d={"status":"preflight","target":TARGET,"writes":0}
    biz=ym.get_business_id()
    if biz!=MARKET_BIZ:raise RuntimeError("Market business drift")
    matches=[x for x in read_rows(biz,"offer-mappings",[SKU]) if (x.get("offer") or {}).get("offerId")==SKU]
    if len(matches)!=1:raise RuntimeError("Market offer mapping not unique")
    record=matches[0]["offer"]
    if record.get("archived"):raise RuntimeError("Market offer archived")
    status,reply=ym._request("POST",f"/v2/campaigns/{MARKET_CAMPAIGN}/offers",json_body={"offerIds":[SKU]},retries=1)
    s=[x for x in (reply.get("result") or {}).get("offers",[]) if x.get("offerId")==SKU]
    if status!=200 or len(s)!=1:raise RuntimeError("Market campaign listing not mapped")
    d.update(before_status=s[0].get("status"),campaign_price=s[0].get("basicPrice"), warnings=s[0].get("warnings"))
    def read_stock():
        st,rs=ym._request("POST",f"/v2/campaigns/{MARKET_CAMPAIGN}/offers/stocks",json_body={"offerIds":[SKU]},retries=1)
        if st!=200 or rs.get("status")!="OK":raise RuntimeError("Market stock read failed")
        z=[stock for w in (rs.get("result") or {}).get("warehouses",[]) for o in (w.get("offers") or []) if o.get("offerId")==SKU for stock in (o.get("stocks") or [])]
        return z
    previous=read_stock()
    d["stock_before"]=previous
    if len(previous)==1 and int(previous[0].get("count") or 0)==TARGET:
        d.update(status="verified_already_five",stock_after=previous);return d
    R["channels"]["market"]=d;save()
    success,fail=ym.update_stocks({SKU:TARGET},single_attempt=True)
    d.update(writes=1,accepted_count=success,write_failures=fail,status="submitted_pending_readback")
    R["channels"]["market"]=d;save()
    if success!=1 or fail:raise RuntimeError("Market did not confirm stock update: "+str(fail)[:250])
    for i in range(13):
        time.sleep(4)
        a=read_stock()
        status,r=ym._request("POST",f"/v2/campaigns/{MARKET_CAMPAIGN}/offers",json_body={"offerIds":[SKU]},retries=1)
        m=[x for x in (r.get("result") or {}).get("offers",[]) if x.get("offerId")==SKU]
        d.update(stock_after=a,readback_attempt=i+1,campaign_status=(m[0].get("status") if m else None),warnings_after=(m[0].get("warnings") if m else None))
        if any(int(x.get("count") or 0)==TARGET for x in a):
            d["status"]="verified";return d
    return d
def avito():
    import avito_stock_client as av
    d={"status":"preflight","target":TARGET,"writes":0,"expected_listing_id":8252041186}
    client=av.StockClient()
    d["stock_before"]=client.read(SKU)
    R["channels"]["avito"]=d;save()
    client.verify_listing(SKU)
    if d["stock_before"]==TARGET:
        d["status"]="verified_already_five";return d
    ack=client.set_quantity(SKU,TARGET)
    d.update(write_ack=ack,writes=1,status="submitted_pending_readback");R["channels"]["avito"]=d;save()
    for i in range(10):
        time.sleep(3)
        a=client.read(SKU)
        d.update(stock_after=a,readback_attempt=i+1)
        if a==TARGET:d["status"]="verified";return d
    return d
def main():
    is_canonical_five()
    R["canonical_verified"]=True;save()
    for name,fn in [("ozon",ozon),("wb",wildberries),("market",market),("avito",avito)]:
        safe(name,fn)
    R["finished_utc"]=datetime.datetime.now(datetime.timezone.utc).isoformat()
    save()
if __name__=="__main__":main()
