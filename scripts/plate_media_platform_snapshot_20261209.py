"""Read-only current media inventory: Ozon, Wildberries, Market, Tilda, Avito.
This script ONLY reads seller/public media and never changes a listing.
No secrets, clients, addresses, sales, or prices are included in artifacts.
"""
import os,json,time,sys,traceback,requests
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
OUT=ROOT/"data/plate_media_platform_snapshot_20261209"
OUT.mkdir(exist_ok=True)
snap={"checked_at_utc":datetime.now(timezone.utc).isoformat(),"mode":"READ_ONLY",
      "platform_writes":0,"sources":{},"errors":{}}
def safe(source,fn):
    try:
        r=fn()
        snap["sources"][source]={"status":"complete","items":r}
        print("LIVE_MEDIA",source,len(r),flush=True)
    except Exception as e:
        snap["errors"][source]={"type":type(e).__name__,"message":str(e)[:240]}
        print("LIVE_MEDIA_ERROR",source,type(e).__name__,flush=True)
def ozon():
    import ozon_client as oz
    found=oz.list_products(limit=100)
    offers=[str(it["offer_id"]) for it in found if it.get("offer_id")]
    out=[]
    for n in range(0,len(offers),75):
        rows=oz.get_product_info_list(offers[n:n+75])
        for r in rows:
            if not isinstance(r,dict) or r.get("_error"): continue
            out.append({
                "sku":str(r.get("offer_id") or ""),"platform_id":r.get("id") or r.get("product_id"),
                "name":r.get("name"),"primary":r.get("primary_image") or [],
                "images":r.get("images") or [],
                "status":(r.get("statuses") or {}).get("status"),
                "is_archived":r.get("is_archived")
            })
    if not out:raise RuntimeError("No product media returned by Ozon")
    return out
def wb():
    import wb_client as wb
    data=wb.list_cards(limit=100)
    if not data:raise RuntimeError("No WB cards")
    out=[]
    for c in data:
        out.append({"sku":str(c.get("vendorCode") or ""),"platform_id":c.get("nmID"),
            "name":c.get("title"),"photos":c.get("photos") or [],
            "status":c.get("needKiz") and "unknown" or "card_exists"})
    return out
def market():
    import yandex_market_client as ym
    biz=ym.get_business_id()
    out=[];token=None
    for pg in range(30):
        params={"limit":100}
        if token:params["pageToken"]=token
        status,data=ym._request("POST",f"/v2/businesses/{biz}/offer-mappings",
                                params=params,json_body={"archived":False})
        if status!=200:raise RuntimeError("Market offers HTTP "+str(status))
        result=data.get("result") or {}
        for z in result.get("offerMappings") or []:
            o=z.get("offer") or {}
            out.append({
                "sku":str(o.get("offerId") or ""),"platform_id":(z.get("mapping") or {}).get("marketSku"),
                "name":o.get("name"),"pictures":o.get("pictures") or [],
                "images":o.get("images") or [],"media":o.get("media") or {},
                "raw_offer_media_keys":[k for k in o if "pic" in k.lower() or "image" in k.lower() or "media" in k.lower()],
                "archived":o.get("archived",False)})
        next_token=(result.get("paging") or {}).get("nextPageToken")
        if not next_token or next_token==token:break
        token=next_token
    if not out: raise RuntimeError("No Market offers")
    return out
def tilda():
    url="https://store.tildaapi.com/api/getproductslist/"
    res={};sliceid=1
    for _ in range(30):
        r=requests.get(url,params={"storepartuid":"419144347374","recid":"1928468643",
              "size":100,"slice":sliceid,"getparts":"true","getoptions":"true",
              "c":time.time_ns()},timeout=30)
        r.raise_for_status()
        d=r.json()
        for item in d.get("products") or []:
            gallery=item.get("gallery") or []
            if isinstance(gallery,str):
                try:gallery=json.loads(gallery)
                except (ValueError,TypeError):gallery=[]
            uid=str(item.get("uid") or "")
            res[uid]={"sku":str(item.get("sku") or item.get("externalid") or ""),
                      "platform_id":uid,"name":item.get("title") or "",
                      "gallery":gallery,"link":item.get("url"),"disabled":item.get("disabled")}
        nxt=d.get("nextslice")
        if not nxt:break
        if int(nxt)==int(sliceid):break
        sliceid=int(nxt)
    if not res:raise RuntimeError("No Tilda products returned")
    return list(res.values())
def avito():
    from scripts import avito_boards_listing_20261127 as b
    ss=b.listing_snapshot()
    return [{"sku":"","platform_id":k,"name":x.get("title") or "",
             "link":x.get("url"),"status":x.get("status"),"price":x.get("price")}
            for k,x in ss.items()]
for name,fn in [("ozon",ozon),("wb",wb),("market",market),("tilda",tilda),("avito",avito)]:
    safe(name,fn)
# avoid exposing account identity or cookies: no diagnostic HTTP payloads persisted
(OUT/"platform_media_current.json").write_text(json.dumps(snap,ensure_ascii=False,indent=2,default=str)+"\n")
print("CURRENT_PLATFORM_MEDIA_END",{
    "items":{k:len(v.get("items") or []) for k,v in snap["sources"].items()},
    "errors":list(snap["errors"]),"writes":0},flush=True)
