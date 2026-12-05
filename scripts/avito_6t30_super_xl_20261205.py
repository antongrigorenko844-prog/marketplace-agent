"""One-time XL purchase after the unique new 6T30 super advertisement becomes ACTIVE.
Only exact feed key leoparts-avito-6t30-super-20261205-01 and its new Avito ID.
Never duplicate charge; maintain purchase-intent ledger BEFORE one PUT.
XL quote must be <=149 RUB (same as owner's prior two promoted ads).
No write while the Avito import is pending or has errors. Runs are repeatable read-only after intent.
"""
import json,os,sys
from pathlib import Path
from datetime import datetime,timezone
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh
KEY="leoparts-avito-6t30-super-20261205-01"
RECEIPT=ROOT/"data/avito_6t30_super_20261205_xl_result.json"
PUB=ROOT/"data/avito_6t30_super_20261205_result.json"
MAX_RUB=149
def check(c,msg):
    if not c:raise ValueError(msg)
def now():return datetime.now(timezone.utc).isoformat()
def put(state):
    state["updated_at_utc"]=now()
    p.write_json(RECEIPT,state)
    p.checkpoint([RECEIPT],live=True)
    print("XL_SUPER6T30",json.dumps({k:state.get(k) for k in ("status","item_id","xl_rub","error_type","operation_id")},ensure_ascii=False),flush=True)
def vas_xl(vals):
    for v in vals if isinstance(vals,list) else []:
        if not isinstance(v,dict):continue
        key=v.get("slug") or v.get("vas_id") or v.get("id") or v.get("name")
        if key in ("xl","XL","XL объявление","XL-объявление"):return True
    return False
def main():
    check(os.environ.get("GITHUB_REF")=="refs/heads/main","Main-only action")
    pub=json.loads(PUB.read_text())
    check(pub["feed_id"]==KEY and pub.get("public_feed_verified") and pub.get("regions_count")==173,
          "Exact new feed not published/verified")
    check(pub.get("third_image")=="03-stand-verified.png" and pub.get("price_rub")==11850,"Published intent changed")
    r=gh("GET","/releases/tags/product-photos").json()
    asset=b.release_asset(r,"avito_tools_feed.xml")
    raw=b.exact_asset_bytes(asset)
    _,ads=b.original_ads(raw)
    check(KEY in ads,"Super ad missing from registered feed")
    x=ET.fromstring(ads[KEY])
    check(x.findtext("Price")=="11850" and x.findtext("Brand")=="GENERAL MOTORS" and
          x.findtext("Promo")=="Manual" and x.findtext("PromoBidcorrectionsPlacement")=="2" and
          len(x.findall("PromoManualOptions/Item"))==pub.get("promo_options_count",173) and len(x.findall("Images/Image"))==5,
          "New feed fields changed or incomplete")
    exact=b.autoload_read("/autoload/v2/items/avito_ids",params={"query":KEY})
    ids={int(y["avito_id"]) for y in exact.get("items",[]) if y.get("ad_id")==KEY and isinstance(y.get("avito_id"),int)}
    check(len(ids)<=1,"Super key linked to multiple ads")
    if not ids:
        print("XL_PENDING_NO_AVITO_ID: scheduled autoload processing pending",flush=True)
        return 0
    item_id=next(iter(ids))
    own=av._request("GET","/core/v1/accounts/self",retries=1)
    uid=own.get("id");check(type(uid)==int,"Account missing")
    info=av._request("GET",f"/core/v1/accounts/{uid}/items/{item_id}/",retries=1)
    if info.get("status")!="active":
        print("XL_PENDING_NOT_ACTIVE",item_id,info.get("status"),flush=True)
        return 0
    # Item detail supplies status/services; the seller listing supplies title/price.
    seller=b.listing_snapshot().get(item_id)
    check(seller and seller.get("status")=="active" and
          int(seller.get("price") or 0)==11850 and
          seller.get("title") in ("Соленоиды и блоки АКПП 6T30 6T40 Gen1 Gen2","Соленоиды 6T30 6T40 6T45 и блоки управления"),
          "New seller listing identity or price mismatched")
    # A newly bound ID and 11850 price identify the one approved listing, not the older Gen1 ad.
    check(item_id!=8425207775 and item_id not in (8580863654,8608623767,8312205273,8477970233),
          "Protected existing listing ID")
    existing=json.loads(RECEIPT.read_text()) if RECEIPT.exists() else {
        "feed_id":KEY,"status":"not_attempted","purchases":0,"other_listings_modified":0}
    check(existing.get("feed_id")==KEY and existing.get("item_id") in (None,item_id),"Scope/ID differs")
    if vas_xl(info.get("vas") or []):
        if existing["status"]!="xl_active_verified":
            existing.update(status="xl_active_verified",item_id=item_id)
            put(existing)
        else:print("XL_ALREADY_ACTIVE_VERIFIED",item_id,flush=True)
        return 0
    if existing["status"]!="not_attempted":
        print("XL_NO_RETRY_EXISTING_INTENT",item_id,existing["status"],flush=True)
        return 0
    quote=av._request("POST",f"/core/v1/accounts/{uid}/vas/prices",
                      json={"itemIds":[item_id]},retries=1)
    check(isinstance(quote,list),"XL quote unavailable")
    subset=[v for v in quote if v.get("itemId")==item_id]
    check(len(subset)==1,"Target XL price quote missing")
    xl=[v for v in subset[0].get("vas",[]) if v.get("slug")=="xl"]
    check(len(xl)==1,"XL service not offered")
    price=xl[0].get("price")
    if type(price) not in (int,float) or not (0<price<=MAX_RUB):
        print("XL_PRICE_ABOVE_PRIOR_LIMIT_NO_PURCHASE",item_id,price,flush=True)
        return 0
    existing.update(item_id=item_id,status="purchase_intent_persisted",
                    intent_at_utc=now(),xl_rub=price)
    put(existing) # persist BEFORE external payment action, no automatic retry
    try:
        result=av._request("PUT",f"/core/v2/items/{item_id}/vas/",
                    json={"slugs":["xl"]},retries=1)
        op=(result.get("xl") or {}).get("operationId") if isinstance(result,dict) else None
        existing.update(status="xl_ordered_pending_activation" if op else "ambiguous_purchase_do_not_retry",
                        operation_id=op,order_at_utc=now(),
                        purchases=1 if op else 0)
    except Exception as ex:
        existing.update(status="ambiguous_purchase_do_not_retry",error_type=type(ex).__name__)
    put(existing)
    try:
        later=av._request("GET",f"/core/v1/accounts/{uid}/items/{item_id}/",retries=1)
        if vas_xl(later.get("vas") or []):
            existing["status"]="xl_active_verified"
            put(existing)
    except Exception as ex:
        print("XL_READBACK_TYPE",type(ex).__name__,flush=True)
    return 0
if __name__=="__main__":
    try:sys.exit(main())
    except Exception as ex:
        print("XL_BLOCKED",type(ex).__name__,str(ex)[:260] if isinstance(ex,ValueError) else "",flush=True)
        raise
