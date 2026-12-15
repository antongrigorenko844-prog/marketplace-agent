"""LEOPARTS live read-only verification of bid ceilings and campaign/adgroup bid modifiers.
Owner requested semantic audit 2026-12-15; no mutations, no secrets printed.
"""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import os, sys, json, urllib.request, urllib.error
ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_spend_control_20261215 as s
from direct_mass_negatives_apply_20261120 import atomic_save

OUT=ROOT/"data/direct_semantic_bidadjustment_check_20261215.json"
CID=716316525

def req():
    token=os.getenv("YANDEX_DIRECT_TOKEN")
    if not token:raise RuntimeError("Missing read-only credential")
    params={
        "SelectionCriteria":{"CampaignIds":[CID],"Levels":["CAMPAIGN","AD_GROUP"]},
        "FieldNames":["Id","CampaignId","AdGroupId","Level","Type"],
        "MobileAdjustmentFieldNames":["BidModifier","OperatingSystemType"],
        "TabletAdjustmentFieldNames":["BidModifier","OperatingSystemType"],
        "DesktopAdjustmentFieldNames":["BidModifier"],
        "DesktopOnlyAdjustmentFieldNames":["BidModifier"],
        "DemographicsAdjustmentFieldNames":["Gender","Age","BidModifier","Enabled"],
        "RetargetingAdjustmentFieldNames":["RetargetingConditionId","BidModifier","Accessible","Enabled"],
        "RegionalAdjustmentFieldNames":["RegionId","BidModifier","Enabled"],
        "VideoAdjustmentFieldNames":["BidModifier"],
        "SmartAdAdjustmentFieldNames":["BidModifier"],
        "SerpLayoutAdjustmentFieldNames":["SerpLayout","BidModifier","Enabled"],
        "IncomeGradeAdjustmentFieldNames":["Grade","BidModifier","Enabled"],
        "AdGroupAdjustmentFieldNames":["BidModifier"],
        "Page":{"Limit":1000}
    }
    headers={"Authorization":"Bearer "+token,
       "Content-Type":"application/json; charset=utf-8","Accept-Language":"en"}
    if os.getenv("YANDEX_DIRECT_LOGIN"):headers["Client-Login"]=os.environ["YANDEX_DIRECT_LOGIN"]
    req=urllib.request.Request("https://api.direct.yandex.com/json/v501/bidmodifiers",method="POST",
        headers=headers,data=json.dumps({"method":"get","params":params}).encode("utf-8"))
    try:
        with urllib.request.urlopen(req,timeout=65) as resp:raw=resp.read(2_000_001)
    except urllib.error.HTTPError as e:
        code=e.code;e.close();raise RuntimeError("BidModifiers.get HTTP "+str(code)) from None
    except Exception:raise RuntimeError("BidModifiers.get read transport failure") from None
    if len(raw)>2_000_000:raise RuntimeError("BidModifiers.get oversize response")
    d=json.loads(raw)
    if d.get("error"):raise RuntimeError("BidModifiers.get error "+str(d["error"].get("error_code"))+
        " "+str(d["error"].get("error_detail"))[:180])
    result=d.get("result",{})
    if result.get("LimitedBy"):raise RuntimeError("BidModifier pagination")
    rows=result.get("BidModifiers",[])
    if not isinstance(rows,list) or any(x.get("CampaignId")!=CID for x in rows):
        raise RuntimeError("Wrong BidModifier inventory")
    return rows

def main():
    d={"status":"started","mode":"read_only","campaign_id":CID,
       "checked_utc":datetime.now(timezone.utc).isoformat()}
    try:
        x=s.read()
        d["weekly_budget_rub"]=s.current_week(x)/1e6
        d["strategy"]=x["campaign"]["UnifiedCampaign"]["BiddingStrategy"]
        keys={k["Id"]:k for k in x["keywords"]}
        counts={"auto25":0,"regular35":0,"premium40":0,"paused50":0,"other":0}
        exceptional=[]
        for b in x["bids"]:
            kid=b["KeywordId"]
            key=keys[kid]
            bid=(b.get("Search")or{}).get("Bid")
            flag=(b.get("Search")or{}).get("AutotargetingSearchBidIsAuto")
            if key["AdGroupId"] in s.GROUPS:
                expected=25 if key["Keyword"]=="---autotargeting" else (
                    40 if s.premium(key["Keyword"]) else 35)
                if bid==expected*1_000_000 and flag=="NO":
                    name={25:"auto25",35:"regular35",40:"premium40"}[expected]
                    counts[name]+=1
                else:
                    exceptional.append({"id":kid,"phrase":key["Keyword"],"bid_micro":bid,
                        "auto_flag":flag,"expected":expected})
            elif bid==50_000_000 and flag=="NO":
                counts["paused50"]+=1
            else:
                counts["other"]+=1
        d["bid_counts"]=counts
        d["exceptional_bids"]=exceptional[:25]
        d["bid_verified"]=counts=={"auto25":4,"regular35":230,"premium40":26,"paused50":12,"other":0} and not exceptional
        try:
            d["bid_modifiers"]=req()
            d["bid_modifier_count"]=len(d["bid_modifiers"])
            d["bid_modifier_status"]="complete"
        except Exception as e:
            d["bid_modifier_status"]="error"
            d["bid_modifier_error"]=str(e)[:300]
        d["status"]="complete" if d["bid_modifier_status"]=="complete" else "partial"
        d["finished_utc"]=datetime.now(timezone.utc).isoformat()
    except Exception as e:
        d["status"]="error";d["readback_error"]=str(e)[:300]
    atomic_save(OUT,d)
    print("DIRECT_BID_CHECK",json.dumps({k:d.get(k) for k in
         ("status","weekly_budget_rub","bid_verified","bid_counts",
          "bid_modifier_count","bid_modifier_status","bid_modifier_error")},
         ensure_ascii=False),flush=True)
    if d["status"]=="error":sys.exit(1)
if __name__=="__main__":main()
