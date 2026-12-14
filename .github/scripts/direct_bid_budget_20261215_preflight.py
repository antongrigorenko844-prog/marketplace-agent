"""Read-only check of LEOPARTS Yandex Direct current weekly budget and keyword bids."""
from __future__ import annotations
import os, sys, json, urllib.request, urllib.error, hashlib
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_owner_semantics_cleanup_20261203 as direct
from direct_mass_negatives_apply_20261120 import atomic_save, phrases

CID=716316525
OUT=ROOT/"data/direct_bid_budget_20261215_preflight.json"
ENDPOINT="https://api.direct.yandex.com/json/v501/keywordbids"

def api(params):
    token=os.environ.get("YANDEX_DIRECT_TOKEN")
    if not token:raise RuntimeError("Missing Direct credential")
    h={"Authorization":"Bearer "+token,
       "Content-Type":"application/json; charset=utf-8",
       "Accept-Language":"en"}
    if os.environ.get("YANDEX_DIRECT_LOGIN"):h["Client-Login"]=os.environ["YANDEX_DIRECT_LOGIN"]
    q=urllib.request.Request(ENDPOINT,method="POST",headers=h,
         data=json.dumps({"method":"get","params":params}).encode())
    try:
        with urllib.request.urlopen(q,timeout=65) as r:raw=r.read(4_000_001)
    except urllib.error.HTTPError as e:
        code=e.code;e.close();raise RuntimeError("KeywordBids.get HTTP "+str(code)) from None
    except Exception:raise RuntimeError("KeywordBids.get transport failure") from None
    if len(raw)>4_000_000:raise RuntimeError("Oversized response")
    data=json.loads(raw)
    if data.get("error"):raise RuntimeError("KeywordBids.get API code "+str(data["error"].get("error_code")))
    result=data.get("result") or {}
    if result.get("LimitedBy"):raise RuntimeError("KeywordBids.get paginated unexpectedly")
    return result

def main():
    scope=direct.read_scope()
    c=scope["campaign"]
    groups={g["Id"]:g["Name"] for g in scope["groups"]}
    keys={x["Id"]:x for x in scope["keywords"]}
    p={"SelectionCriteria":{"CampaignIds":[CID]},
       "FieldNames":["KeywordId","AdGroupId","CampaignId"],
       "SearchFieldNames":["Bid","AutotargetingSearchBidIsAuto"],
       "Page":{"Limit":1000}}
    rows=api(p).get("KeywordBids") or []
    if len(rows)!=len(keys) or {r["KeywordId"] for r in rows}!=set(keys):
        raise RuntimeError("Keyword bid inventory incomplete: "+str(len(rows)))
    b=(c["UnifiedCampaign"]["BiddingStrategy"])
    cap=b["Search"]["HighestPosition"].get("WeeklySpendLimit")
    out={
        "status":"read_only_verified","campaign_id":CID,"checked_utc":datetime.now(timezone.utc).isoformat(),
        "campaign_state":c["State"],"campaign_type":c["Type"],"strategy":b,
        "campaign_negatives_count":len(phrases(c)),
        "groups":{str(k):v for k,v in groups.items()},
        "total_keywords":len(keys),"weekly_budget_micro":cap,
        "keywords":[{
            "id":r["KeywordId"],"group_id":r["AdGroupId"],
            "keyword":keys[r["KeywordId"]]["Keyword"],"state":keys[r["KeywordId"]]["State"],
            "bid_micro":(r.get("Search") or {}).get("Bid"),
            "autobid":(r.get("Search") or {}).get("AutotargetingSearchBidIsAuto")
        } for r in sorted(rows,key=lambda r:r["KeywordId"])],
    }
    atomic_save(OUT,out)
    print(json.dumps({"status":out["status"],"cap_rub":cap/1e6 if cap else None,
        "keywords":len(keys),"auto_count":sum(k["keyword"]=="---autotargeting" for k in out["keywords"]),
        "auto_on":sum(k["keyword"]=="---autotargeting" and k["autobid"]=="YES" for k in out["keywords"]),
        "bid_min_micro":min(k["bid_micro"] for k in out["keywords"] if isinstance(k["bid_micro"],int)),
        "bid_max_micro":max(k["bid_micro"] for k in out["keywords"] if isinstance(k["bid_micro"],int)),
        "missing_bids":sum(not isinstance(k["bid_micro"],int) for k in out["keywords"])},
        ensure_ascii=False),flush=True)

if __name__=="__main__":main()
