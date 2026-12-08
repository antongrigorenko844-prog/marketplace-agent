"""Read-only LEOPARTS cross-channel performance: Ozon posting cohorts and Avito Delivery.
Never writes seller data, promotion settings, prices, orders, or customer identifiers.
The Avito API only covers delivery orders, not all chat/offline sales.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import csv,json,math,os,sys,time
import requests

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import avito_client as av

OUT=ROOT/"data/leoparts_ozon_avito_comparison_20261208.json"
BASE=ROOT/"data/ozon_sales_windows_20261208.json"
REVIEW=ROOT/"data/ozon_profit_first_20261127/review.csv"
MSK=ZoneInfo("Europe/Moscow")
now=datetime.now(timezone.utc)
end=datetime.now(MSK).date()-timedelta(days=1)
first=end-timedelta(days=59)
SELECTED=["0am325025H","0am325025x","0am325025HX","0am325025HXF",
"0am325025HXG","0am325025HXK","0am325025HXE","02E927770AL",
"0am325066ae","0am325025","plita-filtr","plita-filtr-v2",
"plita-filtr-pylniki","plita-filtr-pylniki-sal","plita-filtr-salniki-orig",
"plita-filtr-orig","0cw0am325025","0am325025z","0am325025hfe",
"0AM325587E","WHT001922","0am325091e-set","0am325025m"]
DOC={"checked_utc":now.isoformat(),"source":"READ_ONLY","seller_writes":0,
"dates":{"first":str(first),"end":str(end)},"sections":{},"errors":{}}

def section(name,fn):
    try:DOC["sections"][name]={"status":"ok","result":fn()}
    except Exception as exc:DOC["sections"][name]={"status":"error","error_type":type(exc).__name__,
        "error":str(exc)[:250] if type(exc).__name__ in ("RuntimeError","ValueError") else "API unavailable"}
    print(name,DOC["sections"][name]["status"],flush=True)

def windows():
    return [(f"{days}d_{period}",end-timedelta(days=days*(2 if period=="prior" else 1)-1),
             end-timedelta(days=days if period=="prior" else 0))
            for days in (30,14,7) for period in ("current","prior")]

def prices():
    with REVIEW.open(encoding="utf-8-sig",newline="") as fh:
        rows={r["sku"]:r for r in csv.DictReader(fh,delimiter=";")}
    return {sku:{"title":rows[sku]["title"],"current_price_rub":float(rows[sku]["current_price"] or 0),
            "procurement_reference_rub":float(rows[sku]["cost_rub"] or 0),
            "partial_contribution_rub":float(rows[sku]["current_contribution_rub"] or 0),
            "strategy":rows[sku]["strategy_code"],
            "action_count":int(rows[sku]["current_actions_count"] or 0),
            "snapshot_at":rows[sku]["snapshot_at"]}
            for sku in SELECTED if sku in rows}
section("saved_live_ozon_prices",prices)

def ozon_rows():
    headers={"Client-Id":os.environ["OZON_CLIENT_ID"],"Api-Key":os.environ["OZON_API_KEY"],
             "Content-Type":"application/json"}
    allowed={"FBS":"/v4/posting/fbs/list","FBO":"/v3/posting/fbo/list"}
    offers=set(SELECTED)
    agg={key:{"ordered_units":0,"cancelled_units":0,"delivered_units":0,"ordered_value":0}
         for key in []}
    counters=defaultdict(lambda:Counter())
    coverage=[]
    for channel,path in allowed.items():
        for offset in (0,30):
            lo=first+timedelta(days=offset);hi=lo+timedelta(days=29)
            since=datetime.combine(lo,datetime.min.time(),tzinfo=MSK).astimezone(timezone.utc).isoformat()
            endtime=(datetime.combine(hi+timedelta(days=1),datetime.min.time(),tzinfo=MSK).astimezone(timezone.utc)-timedelta(microseconds=1)).isoformat()
            cursor="";count=0;seen=set();limit=0
            for page in range(100):
                body={"filter":{"since":since,"to":endtime},"limit":100,
                      "with":{"analytics_data":False,"financial_data":False}}
                if channel=="FBO":body["with"]["legal_info"]=False
                if cursor:body["cursor"]=cursor
                elif limit:body["offset"]=limit
                r=requests.post("https://api-seller.ozon.ru"+path,headers=headers,json=body,timeout=40,allow_redirects=False)
                if not r.ok:raise RuntimeError(channel+" orders HTTP "+str(r.status_code))
                obj=r.json();data=obj.get("result",obj)
                items=data if isinstance(data,list) else data.get("postings")
                if not isinstance(items,list):raise RuntimeError("Ozon response schema mismatch")
                more=len(items)>=100 if isinstance(data,list) else bool(data.get("has_next",False))
                for order in items:
                    no=order.get("posting_number")
                    if no in seen:raise RuntimeError("Ozon duplicate posting")
                    seen.add(no)
                    raw=(order.get("in_process_at") or order.get("created_at")) if channel=="FBS" else (order.get("created_at") or order.get("in_process_at"))
                    if not raw:continue
                    day=datetime.fromisoformat(raw.replace("Z","+00:00")).astimezone(MSK).date()
                    if not first<=day<=end:continue
                    cancelled=str(order.get("status","")).lower() in ("cancelled","canceled")
                    delivered=str(order.get("status","")).lower()=="delivered"
                    for line in order.get("products") or []:
                        sku=line.get("offer_id") or "sku:"+str(line.get("sku"))
                        if sku not in offers:continue
                        qty=int(line.get("quantity",0));v=line.get("price",0)
                        value=float(v.get("amount",0) if isinstance(v,dict) else v)
                        if qty<=0 or not math.isfinite(value):continue
                        for key,lo0,hi0 in windows():
                            if not lo0<=day<=hi0:continue
                            c=counters[(key,sku)]
                            c["ordered_units"]+=qty;c["cancelled_units"]+=qty*cancelled
                            c["delivered_units"]+=qty*delivered
                            c["ordered_value"]+=value*qty
                    count+=1
                if not more:break
                if not items:raise RuntimeError("Ozon pagination inconsistent")
                newcursor=data.get("cursor") if isinstance(data,dict) else ""
                if newcursor:
                    if newcursor==cursor:raise RuntimeError("Ozon repeated cursor")
                    cursor=newcursor
                else:
                    if cursor:raise RuntimeError("Ozon lost cursor")
                    limit+=len(items)
            else:raise RuntimeError("Ozon pagination cap")
            coverage.append({"scheme":channel,"from":str(lo),"to":str(hi),"postings":count})
    return {"definition":"Ozon posting creation-day cohorts; statuses reflect snapshot","coverage":coverage,
            "by_sku":{sku:{w:{k:round(v,2) for k,v in counters[(w,sku)].items()}
                 for w,_,_ in windows()} for sku in SELECTED}}
section("ozon_target_sku_windows",ozon_rows)

def avito_orders():
    from_ts=int(datetime.combine(first,datetime.min.time(),tzinfo=MSK).timestamp())
    rows=av.get_orders(date_from=from_ts,max_pages=50)
    result={}
    for key,lo,hi in windows():result[key]={"orders":0,"listed_price_rub":0.,
        "after_delivery_commission_rub":0.,"cancelled":0,"delivered_or_closed":0,
        "items":0}
    unknown_status=Counter()
    for o in rows:
        raw=o.get("createdAt") or o.get("created_at")
        if not raw:continue
        day=datetime.fromisoformat(raw.replace("Z","+00:00")).astimezone(MSK).date()
        state=str(o.get("status") or "").lower()
        info=o.get("prices") or {}
        itemrows=o.get("items") or []
        prices={}
        for k in ("price","total"):
            v=info.get(k,0)
            try:prices[k]=float(v)
            except (ValueError,TypeError):prices[k]=0.
        for key,lo,hi in windows():
            if not lo<=day<=hi:continue
            row=result[key];row["orders"]+=1;row["listed_price_rub"]+=prices["price"]
            row["after_delivery_commission_rub"]+=prices["total"]
            row["cancelled"]+=state in ("cancelled","canceled","rejected")
            row["delivered_or_closed"]+=state in ("delivered","closed")
            row["items"]+=sum(int(item.get("count") or 0) for item in itemrows)
        unknown_status[state]+=1
    for record in result.values():
        record["listed_price_rub"]=round(record["listed_price_rub"],2)
        record["after_delivery_commission_rub"]=round(record["after_delivery_commission_rub"],2)
    return {"definition":"Avito Delivery API orders only; excludes chat/direct/off-platform deals. Gross price and estimated total per order not advertising spend/net profit.",
            "fetched_orders":len(rows),"statuses":dict(unknown_status),"windows":result}
section("avito_delivery_order_windows",avito_orders)

def avito_live_prices():
    index=json.loads((ROOT/"data/avito_catalog_listing_index_20261124.json").read_text(encoding="utf-8"))
    targets={str(x["primary_avito_id"]):x["sku"] for x in index["groups"] if x.get("primary_avito_id") and
             x["sku"] in SELECTED}
    result={}
    for page in range(1,51):
        got=av.list_items(page=page,per_page=100)
        items=got.get("resources") or got.get("items") or []
        if not isinstance(items,list):raise RuntimeError("Avito listings response schema")
        for o in items:
            avito_id=str(o.get("id"))
            if avito_id in targets:
                result[targets[avito_id]]={"avito_id":avito_id,"title":o.get("title"),
                    "live_price_rub":o.get("price"),"status":o.get("status")}
        if len(items)<100:break
    else:raise RuntimeError("Avito list pagination cap")
    return {"matched_live":result,"reference_index_age":"2026-11-24",
            "missing_mappings":sorted(set(targets.values())-set(result))}
section("avito_live_product_prices",avito_live_prices)

OUT.parent.mkdir(parents=True,exist_ok=True)
OUT.write_text(json.dumps(DOC,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print("COMPARISON_REPORT",json.dumps({"statuses":{k:v["status"] for k,v in DOC["sections"].items()},
      "write_count":DOC["seller_writes"],"output":str(OUT)},ensure_ascii=False))
