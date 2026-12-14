"""Read-only after-budget reconciliation for owner-approved LEOPARTS Direct settings."""
from __future__ import annotations
import json,os,sys
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_spend_control_20261215 as s
from direct_mass_negatives_apply_20261120 import atomic_save
OUT=ROOT/"data/direct_spend_control_diag_20261215.json"
def main():
    fresh=s.read()
    audit=json.loads(s.AUDIT.read_text(encoding="utf-8"))
    old_s=audit["strategy"]
    new_s=fresh["campaign"]["UnifiedCampaign"]["BiddingStrategy"]
    st_old=json.loads(json.dumps(old_s))
    st_new=json.loads(json.dumps(new_s))
    st_old["Search"]["HighestPosition"].pop("WeeklySpendLimit",None)
    st_new["Search"]["HighestPosition"].pop("WeeklySpendLimit",None)
    ab={x["id"]:x for x in audit["keywords"]}
    ck={x["Id"]:x for x in fresh["keywords"]}
    fb={b["KeywordId"]:s.norm_row(b) for b in fresh["bids"]}
    keys_diff=[]
    bid_diff=[]
    for kid,a in ab.items():
        c=ck[kid];v=fb[kid]
        if (a["keyword"],a["group_id"],a["state"]) != (c["Keyword"],c["AdGroupId"],c["State"]):
            keys_diff.append(kid)
        if (a["bid_micro"],a["autobid"]) != (v["bid_micro"],v["autobid"]):
            bid_diff.append({"id":kid,"before_bid":a["bid_micro"],"after_bid":v["bid_micro"],
                "before_auto":a["autobid"],"after_auto":v["autobid"]})
    gs={g["Id"]:g["Name"] for g in fresh["groups"]}
    d={"status":"read_only","checked_utc":datetime.now(timezone.utc).isoformat(),
       "budget_rub":s.current_week(fresh)/1e6,
       "strategy_other_than_budget_same":st_old==st_new,
       "strategy_before":old_s,"strategy_current":new_s,
       "keyword_inventory_same":not keys_diff,"keyword_differences":keys_diff,
       "bid_inventory_same":not bid_diff,"bid_differences":bid_diff[:20],
       "bid_difference_count":len(bid_diff),
       "group_identity_same":{str(k):v for k,v in gs.items()}==audit["groups"],
       "groups_current":[{"id":g["Id"],"name":g["Name"],"status":g["Status"]} for g in fresh["groups"]],
       "ads_current":[{"id":a["Id"],"group_id":a["AdGroupId"],"state":a["State"],"status":a["Status"]} for a in fresh["ads"]],
       "campaign_neg_count":len(s.phrases(fresh["campaign"])),
       "auto_current":[{"id":x["KeywordId"],"group":x["AdGroupId"],"bid":(x.get("Search")or{}).get("Bid"),
             "flag":(x.get("Search")or{}).get("AutotargetingSearchBidIsAuto")} for x in fresh["bids"]
             if ck[x["KeywordId"]]["Keyword"]=="---autotargeting"]}
    atomic_save(OUT,d)
    print(json.dumps({k:d[k] for k in ("budget_rub","strategy_other_than_budget_same",
     "keyword_inventory_same","bid_inventory_same","bid_difference_count","group_identity_same",
     "campaign_neg_count")},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
