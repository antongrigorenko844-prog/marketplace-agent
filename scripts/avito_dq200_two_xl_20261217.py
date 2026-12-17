"""LEOPARTS: owner-approved one-time XL only for two shown DQ200 ads.

Owner-confirmed prices 2026-12-17: 29 800 RUB (with warranty) and
33 800 RUB (without exchange). No other ad, photos, price, feeds,
regional bids, search multipliers, budgets, or promotions are touched.
Quote/verify each before an individually guarded paid service activation.
No automatic retry if an Avito charge might already have gone through.
"""
from __future__ import annotations
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p
from scripts import avito_boards_listing_20261127 as board

OUT=ROOT/"data/avito_dq200_two_xl_20261217_receipt.json"
TARGETS={
    8477970233: {"price":29800,"has_title":"с гарантией","label":"29800 warranty"},
    8312205273: {"price":33800,"has_title":"без обмена","label":"33800 no exchange"},
}
MAX_RUB_PER_ITEM=149
MAX_TOTAL_RUB=298

def now():
    return datetime.now(timezone.utc).isoformat()

def require(cond,message):
    if not cond:
        raise RuntimeError(message)

def save(j):
    j["updated_at_utc"]=now()
    p.write_json(OUT,j)
    p.checkpoint([OUT],live=True)
    print("AVITO_DQ200_TWO_XL",json.dumps({
        "status":j.get("status"),
        "items":{k:{
           key:rec.get(key)
           for key in ("status","quote_rub","operation_id","xl_finish_time")
           if rec.get(key) is not None
        } for k,rec in j.get("items",{}).items()},
        "other_listings_modified":j.get("other_listings_modified"),
    },ensure_ascii=False),flush=True)

def get_user():
    result=av._request("GET","/core/v1/accounts/self",retries=1)
    uid=result.get("id")
    require(type(uid)==int,"Authorized Avito account not available")
    return uid

def item_info(uid,ident):
    x=av._request("GET",f"/core/v1/accounts/{uid}/items/{ident}/",retries=1)
    require(x.get("status")=="active","Target ad not active: "+str(ident))
    return x

def read_xl(info):
    services=info.get("vas") or []
    require(isinstance(services,list),"VAS field response shape unknown")
    for val in services:
        if not isinstance(val,dict):
            continue
        key=val.get("vas_id") or val.get("slug") or val.get("id") or val.get("name")
        if str(key).lower() not in ("xl","xl объявление","xl-объявление"):
            continue
        until=val.get("finish_time") or val.get("finishTime") or val.get("endTime")
        if until:
            try:
                end=datetime.fromisoformat(str(until).replace("Z","+00:00"))
                dt=end.date()
                if dt < datetime.now(timezone.utc).date():
                    continue
            except (ValueError, TypeError):
                # Unknown date format: conservatively treat as active,
                # do not risk charging twice.
                pass
        return {"active":True,"finish_time":until}
    return {"active":False,"finish_time":None}

def seller_listing_check(snapshot):
    require(set(TARGETS).issubset(snapshot),"Missing one of two screenshot ads")
    for ident,wanted in TARGETS.items():
        x=snapshot[ident]
        name=str(x.get("title") or "").lower()
        require(x.get("status")=="active" and int(x.get("price") or 0)==wanted["price"],
            f"Ad {ident} no longer active at screenshot price")
        require("мехатроник" in name and "dq200" in name and wanted["has_title"] in name,
            f"Ad {ident} title differs from screenshot")
    return True

def quote_prices(uid,ids):
    if not ids:
        return {}
    response=av._request("POST",f"/core/v1/accounts/{uid}/vas/prices",
                         json={"itemIds":ids},retries=1)
    require(isinstance(response,list),"Unexpected Avito VAS quote response")
    out={}
    for row in response:
        if row.get("itemId") not in ids:
            continue
        offers=[it for it in row.get("vas",[]) if isinstance(it,dict)
                and it.get("slug")=="xl"]
        require(len(offers)==1,"Missing distinct XL offer for "+str(row["itemId"]))
        v=offers[0].get("price")
        require(type(v) in (float,int) and v>0,"Invalid XL price quote")
        out[int(row["itemId"])]=v
    require(set(out)==set(ids),"XL quote missing an approved item")
    return out

def main():
    require(os.environ.get("GITHUB_REF")=="refs/heads/main",
            "Only run on the protected main branch")
    p.current_main()
    if OUT.exists():
        j=json.loads(OUT.read_text(encoding="utf-8"))
    else:
        j={
          "operation":"LEOPARTS_DQ200_2_XL_20261217",
          "owner_approved":True,
          "approval":"пожалуйста продли XL на двух объявлениях 29800 и 33800",
          "created_at_utc":now(),
          "status":"preflight",
          "price_limit_per_item_rub":MAX_RUB_PER_ITEM,
          "total_price_limit_rub":MAX_TOTAL_RUB,
          "other_listings_modified":0,
          "listing_contents_modified":0,
          "other_services_purchased":0,
          "items":{str(i):{"status":"not_attempted",
             "expected_price_rub":v["price"]} for i,v in TARGETS.items()},
        }
    require(j.get("operation")=="LEOPARTS_DQ200_2_XL_20261217"
            and set(j.get("items",{}))==set(map(str,TARGETS)),
            "Unrecognized receipt state; refusing any paid action")
    uid=get_user()
    snapshot=board.listing_snapshot()
    seller_listing_check(snapshot)
    infos={ident:item_info(uid,ident) for ident in TARGETS}
    unseen=[]
    for ident in TARGETS:
        key=str(ident)
        rec=j["items"][key]
        active=read_xl(infos[ident])
        if active["active"]:
            rec.update(status="xl_active_verified",
                       xl_finish_time=active["finish_time"],verified_at_utc=now())
        elif rec["status"]!="not_attempted":
            rec.update(status="previous_purchase_intent_not_verified_no_retry")
        else:
            unseen.append(ident)
    save(j)
    if unseen:
        quotes=quote_prices(uid,unseen)
        j["quoted_rub"]={str(k):v for k,v in quotes.items()}
        j["quoted_total_rub"]=sum(quotes.values())
        j["price_quote_read_at_utc"]=now()
        save(j)
        # Seller price ceiling based on confirmed 7-day XL charges
        # seen for the same Avito account in November/December.
        if (any(q>MAX_RUB_PER_ITEM for q in quotes.values())
            or sum(quotes.values())>MAX_TOTAL_RUB):
            j["status"]="blocked_price_higher_than_previous_7day_XL"
            save(j)
            return
        for ident in unseen:
            key=str(ident)
            rec=j["items"][key]
            # Refresh before each charge; never buy twice.
            info=item_info(uid,ident)
            if read_xl(info)["active"]:
                rec.update(status="xl_active_verified",
                           xl_finish_time=read_xl(info)["finish_time"])
                save(j)
                continue
            require(rec["status"]=="not_attempted",
                    "Existing purchase intent, no repeat charges")
            rec.update(status="purchase_intent_persisted",
                       quote_rub=quotes[ident],intent_at_utc=now())
            save(j)  # MUST be durable BEFORE a single paid API request
            try:
                api=av._request("PUT",f"/core/v2/items/{ident}/vas/",
                                json={"slugs":["xl"]},retries=1)
                operation=((api or {}).get("xl") or {}).get("operationId") \
                          if isinstance(api,dict) else None
                if operation is not None:
                    rec.update(status="xl_ordered_pending_activation",
                               operation_id=operation,api_ordered_at_utc=now())
                else:
                    rec.update(status="ambiguous_purchase_no_retry",
                               api_response_type=type(api).__name__,
                               api_ordered_at_utc=now())
            except Exception as ex:
                rec.update(status="ambiguous_purchase_no_retry",
                           error_type=type(ex).__name__)
            save(j)
            try:
                checked=read_xl(item_info(uid,ident))
                if checked["active"]:
                    rec.update(status="xl_active_verified",
                               xl_finish_time=checked["finish_time"],
                               verified_at_utc=now())
                save(j)
            except Exception as exc:
                rec["readback_error_type"]=type(exc).__name__
                save(j)
    # Activation may be asynchronous; read-only polling, never repeat a paid request.
    for attempt in range(6):
        if all(j['items'][str(k)]['status']=='xl_active_verified' for k in TARGETS):
            break
        time.sleep(10)
        for ident in TARGETS:
            rec=j['items'][str(ident)]
            if rec['status']=='xl_active_verified':
                continue
            try:
                checked=read_xl(item_info(uid,ident))
                if checked['active']:
                    rec.update(status='xl_active_verified',xl_finish_time=checked['finish_time'],verified_at_utc=now())
            except Exception as exc:
                rec['readback_error_type']=type(exc).__name__
        save(j)
    statuses=[j["items"][str(k)]["status"] for k in TARGETS]
    if all(x=="xl_active_verified" for x in statuses):
        j["status"]="both_xl_active_verified"
    elif all(x in ("xl_active_verified","xl_ordered_pending_activation") for x in statuses):
        j["status"]="both_xl_ordered_waiting_activation"
    else:
        j["status"]="partial_or_ambiguous_no_retry"
    save(j)
    print("XL_DQ200_FINAL",j["status"],flush=True)

if __name__=="__main__":
    main()
