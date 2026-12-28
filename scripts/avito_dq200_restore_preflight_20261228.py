"""Read-only preflight for restoring the expired DQ200 Avito super listing."""
from __future__ import annotations
import json, os, sys, hashlib
from pathlib import Path
from datetime import datetime, timezone
import requests
from openpyxl import load_workbook
from io import BytesIO

ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT); sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p

ITEM_ID=8477970233
FEED_ID="leoparts-avito-dq200-cover-20261126-01"
FEED_NAME="LEOPARTS мехатроник DQ200"
FEED_URL="https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/avito_dq200_new_20261126.xlsx"
OUT=ROOT/"data/avito_dq200_restore_preflight_20261228.json"

def safe(path, params=None):
    try: return {"data":av._request("GET",path,retries=1,params=params) if params else av._request("GET",path,retries=1)}
    except Exception as e: return {"error_type":type(e).__name__,"error":str(e)[:350]}

def report_items(kind):
    base=f"/autoload/v4/uploads/{kind}"
    head=safe(base)
    if "data" not in head: return {"report":head,"matches":[]}
    report=head["data"]; rows=[]
    for page in range(1,21):
        part=safe(base+"/items",{"page":page,"perPage":100})
        if "data" not in part: return {"report":{k:report.get(k) for k in ("upload_id","status","started_at","finished_at","listing_fees","feed_urls")},"page_error":part,"matches":[]}
        batch=part["data"].get("items")
        if not isinstance(batch,list): return {"report":report,"shape":part["data"],"matches":[]}
        rows.extend(batch)
        if len(batch)<100: break
    matches=[x for x in rows if str(x.get("ad_id"))==FEED_ID or x.get("avito_id")==ITEM_ID]
    return {"report":{k:report.get(k) for k in ("upload_id","status","started_at","finished_at","listing_fees","feed_urls","section_stats")},"total_rows":len(rows),"matches":matches}

def main():
    out={"checked_at_utc":datetime.now(timezone.utc).isoformat(),"item_id":ITEM_ID,"feed_id":FEED_ID}
    uid=safe("/core/v1/accounts/self")
    if "data" not in uid: raise RuntimeError("Avito account lookup failed: "+str(uid))
    account=uid["data"].get("id")
    out["account_id_present"]=type(account) is int
    if type(account) is int:
        out["direct_item"]=safe(f"/core/v1/accounts/{account}/items/{ITEM_ID}/")
    out["active_items"]=safe("/core/v1/items",{"page":1,"per_page":100,"status":"active"})
    out["old_items"]=safe("/core/v1/items",{"page":1,"per_page":100,"status":"old"})
    profile=safe("/autoload/v2/profile")
    if "data" in profile:
        v=profile["data"]
        feeds=v.get("feeds_data") or []
        out["profile"]={"autoload_enabled":v.get("autoload_enabled"),"allow_pay_over_limit":v.get("allow_pay_over_limit"),"uploadMode":v.get("uploadMode"),"schedule":v.get("schedule"),"feeds":[{"feed_name":f.get("feed_name"),"feed_url":f.get("feed_url")} for f in feeds if isinstance(f,dict)],"target_feed_registered":any(f.get("feed_url")==FEED_URL for f in feeds if isinstance(f,dict))}
    else: out["profile"]=profile
    out["current_upload"]=report_items("current")
    out["last_successful_upload"]=report_items("last_successful")
    out["feed_binding"]=safe("/autoload/v2/items/avito_ids",{"query":FEED_ID})
    try:
        response=requests.get(FEED_URL,timeout=60)
        response.raise_for_status()
        raw=response.content
        wb=load_workbook(BytesIO(raw),read_only=True,data_only=True)
        found=[]
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                vals=[c.value for c in row]
                if FEED_ID in vals:
                    rid=row[0].row
                    found.append({"sheet":ws.title,"row":rid,"values":[str(v) if v is not None else None for v in vals]})
        wb.close()
        out["feed_file"]={"http_status":response.status_code,"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest(),"matches":found}
    except Exception as e: out["feed_file"]={"error_type":type(e).__name__,"error":str(e)[:350]}
    out["mutations"]=0
    p.write_json(OUT,out)
    p.checkpoint([OUT],live=True)
    print("DQ200_RESTORE_PREFLIGHT",json.dumps({
        "profile":out.get("profile"),
        "direct_item":out.get("direct_item"),
        "feed_file":out.get("feed_file"),
        "current_matches":out.get("current_upload",{}).get("matches"),
        "last_successful_matches":out.get("last_successful_upload",{}).get("matches"),
        "mutations":0
    },ensure_ascii=False)[:12000],flush=True)

if __name__=="__main__": main()
