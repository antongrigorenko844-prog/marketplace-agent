"""Owner-approved Direct spend-control rollout 2026-12-15.

Exactly two writes in one campaign:
1. Lower highest-position manual-search weekly budget 4000 -> 2000 RUB.
2. For 4 active DQ200 groups, set per-keyword manual search bids to
   25 RUB autotargeting, 35 RUB normal, 40 RUB selected high purchase-intent.
No bid increases, no writes to 2 paused groups, no automatic bid, no RСЯ,
keywords/ad texts, goals, regions, or negatives changes. Journal before each
write; read back all mutations. On ambiguity, never retry automatically.
"""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json, os, re, subprocess, sys, urllib.request, urllib.error

ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_bid_budget_20261215_preflight as scan
from direct_mass_negatives_apply_20261120 import (
    Client,campaign_read,GROUP_GET,ADS_GET,stable,phrases,atomic_save
)
import direct_preflight_20261120 as reader

CID=716316525
NAME="Leoparts | DQ200 | Товарная ЕПК | Поиск | Тест"
OLD=4_000_000_000
WEEK=2_000_000_000
MICRO=1_000_000
GROUPS={
    5826171512:"DQ200 | Мехатроники без платы | Поиск",
    5826183946:"DQ200 | Мехатроники с платой | Поиск",
    5826320196:"Название: DQ200 | Электронные платы | Поиск.",
    5828476541:"DQ200 | Мехатроники общий запрос | Поиск",
}
PAUSED={5828501772,5828501773}
OUT=ROOT/"data/direct_spend_control_20261215_result.json"
AUDIT=ROOT/"data/direct_bid_budget_20261215_preflight.json"
BASE="https://api.direct.yandex.com/json/v501/"

def need(ok,msg):
    if not ok:raise RuntimeError(msg)

def now():return datetime.now(timezone.utc).isoformat()

def normalized(x):return json.dumps(stable(x),ensure_ascii=False,sort_keys=True,separators=(",",":"))

def save(j):
    j["updated_utc"]=now()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=175)
    print("DIRECT_SPEND_CONTROL",json.dumps({k:j.get(k) for k in (
        "status","budget_verified","bids_verified","selected_count",
        "premium_count","regular_count","auto_count","error")},
        ensure_ascii=False),flush=True)

def api(service,method,params):
    need((service,method) in (("campaigns","update"),("keywordbids","set")),
         "Write service/method disallowed")
    token=os.environ.get("YANDEX_DIRECT_TOKEN")
    need(bool(token),"Missing Direct API token")
    headers={"Authorization":"Bearer "+token,
        "Content-Type":"application/json; charset=utf-8",
        "Accept-Language":"en"}
    if os.environ.get("YANDEX_DIRECT_LOGIN"):
        headers["Client-Login"]=os.environ["YANDEX_DIRECT_LOGIN"]
    req=urllib.request.Request(BASE+service,method="POST",headers=headers,
        data=json.dumps({"method":method,"params":params},ensure_ascii=False).encode())
    try:
        with urllib.request.urlopen(req,timeout=90) as res:
            raw=res.read(4_000_001)
    except urllib.error.HTTPError as exc:
        code=exc.code;exc.close()
        raise RuntimeError(service+"."+method+" HTTP "+str(code)+"; no automatic retry") from None
    except Exception:
        raise RuntimeError(service+"."+method+" transport failure; no automatic retry") from None
    need(len(raw)<=4_000_000,"API response oversized")
    try:body=json.loads(raw)
    except (ValueError,UnicodeError):
        raise RuntimeError(service+"."+method+" invalid response") from None
    if body.get("error"):
        error=body["error"]
        raise RuntimeError(service+"."+method+" API code "+str(error.get("error_code"))+
            " detail "+str(error.get("error_detail") or error.get("error_string"))[:180])
    result=body.get("result")
    need(isinstance(result,dict),"Missing result object")
    return result

def read():
    client=Client("check")
    c=campaign_read(client)
    g_result=client("adgroups","get",GROUP_GET)
    a_result=client("ads","get",ADS_GET)
    groups=sorted(g_result.get("AdGroups") or [],key=lambda x:x["Id"])
    ads=sorted(a_result.get("Ads") or [],key=lambda x:x["Id"])
    keys=sorted(reader.keywords(),key=lambda x:x["Id"])
    need(not g_result.get("LimitedBy") and not a_result.get("LimitedBy"),
         "Unexpected pagination")
    need(c.get("Id")==CID and c.get("Name")==NAME and
         c.get("Type")=="UNIFIED_CAMPAIGN" and
         c.get("State")=="ON" and
         len(phrases(c))==700,
         "Campaign identity/negative inventory drift")
    need(len(groups)==6 and len(ads)==8 and len(keys)==272,
         "Expected six groups, eight ads and 272 keywords")
    need({g["Id"] for g in groups}==set(GROUPS)|PAUSED,
         "Group inventory drift")
    need(all(g["CampaignId"]==CID for g in groups+ads+keys),
         "Cross campaign objects returned")
    need(all(g["Name"]==GROUPS[g["Id"]] and g["Status"]=="ACCEPTED"
         for g in groups if g["Id"] in GROUPS),
         "Active group identity/status changed")
    strategy=c["UnifiedCampaign"]["BiddingStrategy"]
    need(strategy["Search"]["BiddingStrategyType"]=="HIGHEST_POSITION" and
         strategy["Network"]["BiddingStrategyType"]=="SERVING_OFF",
         "Manual search/RСЯ baseline changed")
    p={"SelectionCriteria":{"CampaignIds":[CID]},
       "FieldNames":["KeywordId","AdGroupId","CampaignId"],
       "SearchFieldNames":["Bid","AutotargetingSearchBidIsAuto"],
       "Page":{"Limit":1000}}
    br=scan.api(p)
    need(not br.get("LimitedBy"),"Bid pagination")
    bids=br.get("KeywordBids") or []
    keys_by_id={k["Id"]:k for k in keys}
    need(len(bids)==len(keys_by_id) and
         {r["KeywordId"] for r in bids}==set(keys_by_id) and
         all(r["CampaignId"]==CID and
             r["AdGroupId"]==keys_by_id[r["KeywordId"]]["AdGroupId"]
             for r in bids),"Incomplete or mismatched bid response")
    bids=sorted(bids,key=lambda r:r["KeywordId"])
    return {"campaign":c,"groups":groups,"ads":ads,"keywords":keys,"bids":bids}

def current_week(s):
    return s["campaign"]["UnifiedCampaign"]["BiddingStrategy"]["Search"]["HighestPosition"].get("WeeklySpendLimit")

def budget_agnostic(c):
    z=deepcopy(c)
    z.pop("State",None);z.pop("Status",None)
    z["UnifiedCampaign"]["BiddingStrategy"]["Search"]["HighestPosition"].pop(
        "WeeklySpendLimit",None)
    return stable(z)

def premium(key):
    q=key.lower()
    return bool(
        re.search(r"(купить|заказать|цена)",q) and
        re.search(r"(мехатрон|плат[ауые]|0am|0cw)",q) and
        re.search(r"(dq200|дсг ?7|dsg ?7|0am|0cw)",q))

def norm_row(b):
    return {"id":b["KeywordId"],"group_id":b["AdGroupId"],
            "bid_micro":(b.get("Search") or {}).get("Bid"),
            "autobid":(b.get("Search") or {}).get("AutotargetingSearchBidIsAuto")}

def check_audit(s):
    need(AUDIT.exists(),"Missing recent read-only preflight")
    audit=json.loads(AUDIT.read_text(encoding="utf-8"))
    need(audit.get("status")=="read_only_verified" and
         audit.get("campaign_id")==CID and
         audit.get("weekly_budget_micro")==OLD and
         audit.get("total_keywords")==272,
         "Owner-approved 4000 RUB baseline not found")
    need(audit["strategy"]==s["campaign"]["UnifiedCampaign"]["BiddingStrategy"],
         "Campaign strategy changed after read-only audit")
    d={k["Id"]:k for k in s["keywords"]}
    bids={r["KeywordId"]:r for r in s["bids"]}
    need(len(audit["keywords"])==len(d),"Audit keyword count changed")
    for a in audit["keywords"]:
        k=d.get(a["id"]);b=bids.get(a["id"])
        need(k is not None and b is not None and
             a["keyword"]==k["Keyword"] and
             a["group_id"]==k["AdGroupId"] and
             a["state"]==k["State"] and
             a["bid_micro"]==norm_row(b)["bid_micro"] and
             a["autobid"]==norm_row(b)["autobid"],
             "Keyword or bid drifted since preflight ID "+str(a["id"]))

def plan(s):
    d={k["Id"]:k for k in s["keywords"]}
    changes=[]
    wanted={}
    counts=Counter()
    for b in s["bids"]:
        k=d[b["KeywordId"]]
        if k["AdGroupId"] not in GROUPS or k["State"]!="ON":
            continue
        auto=k["Keyword"]=="---autotargeting"
        typ="auto" if auto else ("premium" if premium(k["Keyword"]) else "regular")
        limit={"auto":25,"regular":35,"premium":40}[typ]*MICRO
        old=(b.get("Search") or {}).get("Bid")
        need(isinstance(old,int) and old>=MICRO,
             "Non-numeric/too-low search bid on "+str(k["Id"]))
        need((b.get("Search") or {}).get("AutotargetingSearchBidIsAuto")=="NO",
             "Unexpected automatic bidding flag on "+str(k["Id"]))
        # Never increase any bid; all currently 50 RUB, as read-only audit confirms.
        target=min(old,limit)
        wanted[k["Id"]]=target
        counts[typ]+=1
        if target!=old:
            row={"KeywordId":k["Id"],"SearchBid":target}
            if auto:row["AutotargetingSearchBidIsAuto"]="NO"
            changes.append(row)
    need(counts=={"auto":4,"regular":230,"premium":26},
         "Unexpected active keyword classification "+str(dict(counts)))
    need(len(wanted)==260 and len(changes)==260 and
         {x["KeywordId"] for x in changes}==set(wanted),
         "Not all 260 active bids require the expected reduction")
    need(all(set(x) in ({"KeywordId","SearchBid"},
        {"KeywordId","SearchBid","AutotargetingSearchBidIsAuto"}) for x in changes),
        "Unexpected bid update fields")
    return changes,wanted,counts

def verify_budget(before,after):
    return (current_week(after)==WEEK and
        budget_agnostic(after["campaign"])==budget_agnostic(before["campaign"]) and
        stable(after["groups"])==stable(before["groups"]) and
        stable(after["ads"])==stable(before["ads"]) and
        stable(after["keywords"])==stable(before["keywords"]) and
        stable(after["bids"])==stable(before["bids"]))

def verify_all(before,after,wanted):
    before_bids={b["KeywordId"]:b for b in before["bids"]}
    after_bids={b["KeywordId"]:b for b in after["bids"]}
    details={"changed":0,"auto_25":0,"premium_40":0,"regular_35":0,
        "outside_untouched":0,"all_bids_and_flags_correct":True}
    for kid,b in before_bids.items():
        a=after_bids.get(kid)
        if a is None:details["all_bids_and_flags_correct"]=False;continue
        bsearch=b.get("Search") or {}
        asearch=a.get("Search") or {}
        if kid in wanted:
            target=wanted[kid]
            good=(asearch.get("Bid")==target and
                  asearch.get("AutotargetingSearchBidIsAuto")=="NO" and
                  a["AdGroupId"]==b["AdGroupId"])
            details["changed"]+=int(good)
            if not good:details["all_bids_and_flags_correct"]=False
            # Preserve per-keyword response fields other than the approved bid.
            bb=deepcopy(b); aa=deepcopy(a)
            for x in (bb,aa):
                x.setdefault("Search",{}).pop("Bid",None)
                x.setdefault("Search",{}).pop("AutotargetingSearchBidIsAuto",None)
            if stable(bb)!=stable(aa):
                details["all_bids_and_flags_correct"]=False
        else:
            details["outside_untouched"]+=1
            if stable(a)!=stable(b):details["all_bids_and_flags_correct"]=False
    others={
        "weekly_2000":current_week(after)==WEEK,
        "campaign_fields_unchanged":budget_agnostic(after["campaign"])==budget_agnostic(before["campaign"]),
        "groups_unchanged":stable(before["groups"])==stable(after["groups"]),
        "ads_unchanged":stable(before["ads"])==stable(after["ads"]),
        "keyword_objects_unchanged":stable(before["keywords"])==stable(after["keywords"]),
    }
    details["all_verified"]=(details["all_bids_and_flags_correct"] and
        all(others.values()) and details["changed"]==260 and details["outside_untouched"]==12)
    details["other_checks"]=others
    return details

def run():
    need(os.getenv("GITHUB_REF")=="refs/heads/main" and
         os.getenv("GITHUB_RUN_ATTEMPT")=="1","Main branch first run only")
    need(not OUT.exists(),"Existing attempt receipt; never blindly rerun")
    before=read()
    need(current_week(before)==OLD,"Live weekly budget no longer 4,000 RUB")
    check_audit(before)
    changes,wanted,counts=plan(before)
    st=deepcopy(before["campaign"]["UnifiedCampaign"]["BiddingStrategy"])
    need(set(st)=={"Search","Network"} and
         set(st["Search"])=={"BiddingStrategyType","HighestPosition","PlacementTypes"} and
         set(st["Search"]["HighestPosition"])=={"WeeklySpendLimit"} and
         st["Network"]=={"BiddingStrategyType":"SERVING_OFF"},
         "Unexpected search strategy fields: refuse to overwrite")
    st["Search"]["HighestPosition"]["WeeklySpendLimit"]=WEEK
    update_budget={"Campaigns":[{"Id":CID,"UnifiedCampaign":{"BiddingStrategy":st}}]}
    update_bids={"KeywordBids":changes}
    j={
        "operation":"LEOPARTS_DIRECT_OWNER_APPROVED_SPEND_CONTROL_20261215",
        "approval":"недельный бюджет 2000, автотаргетинг 25, обычные 35, самые целевые 40 — согласен делай",
        "campaign_id":CID,"started_utc":now(),"status":"preflight_ready",
        "budget_before_rub":4000,"budget_target_rub":2000,
        "selected_count":260,"premium_count":counts["premium"],
        "regular_count":counts["regular"],"auto_count":counts["auto"],
        "bid_before_rub":50,
        "budget_write_attempted":False,"bid_write_attempted":False,
        "budget_verified":False,"bids_verified":False,
        "target_keyword_ids":sorted(wanted),
        "preflight_evidence":str(AUDIT),
    }
    save(j)
    fresh=read()
    need(normalized(fresh)==normalized(before),"Campaign/bids changed before budget write")
    j.update(status="budget_write_intent",budget_write_attempted=True,budget_write_utc=now())
    save(j)
    try:
        res=api("campaigns","update",update_budget)
        items=res.get("UpdateResults") or []
        j["budget_api_ack"]=(len(items)==1 and items[0].get("Id")==CID and
                             not items[0].get("Errors"))
        j["budget_warnings"]=[x.get("Warnings") for x in items if x.get("Warnings")]
    except Exception as exc:
        j["budget_api_error"]=str(exc)[:220];j["budget_api_ack"]=False
    after_budget=read()
    j["budget_verified"]=verify_budget(before,after_budget)
    j["budget_after_rub"]=current_week(after_budget)/MICRO
    j["status"]="budget_verified" if j["budget_verified"] else "budget_failed_do_not_retry"
    save(j)
    need(j["budget_verified"],"Budget 2000 not verified. No bid writes.")
    need(j["budget_api_ack"],"Budget write acknowledgement missing. No bid writes.")
    # Do not override concurrent owner changes between the two steps.
    latest=read()
    need(normalized(latest)==normalized(after_budget),
         "Concurrent changes detected between budget and bids")
    j.update(status="bids_write_intent",bid_write_attempted=True,bids_write_utc=now())
    save(j)
    try:
        result=api("keywordbids","set",update_bids)
        rows=result.get("SetResults") or []
        j["bid_api_ack"]=(len(rows)==260 and
            {x.get("KeywordId") for x in rows}==set(wanted) and
            all(not x.get("Errors") for x in rows))
        j["bid_warnings"]={
            str(x.get("KeywordId")):x.get("Warnings")
            for x in rows if x.get("Warnings")
        }
    except Exception as exc:
        j["bid_api_error"]=str(exc)[:220];j["bid_api_ack"]=False
    final=read()
    results=verify_all(before,final,wanted)
    j["verification"]=results
    j["bids_verified"]=results["all_verified"]
    j["status"]="applied_verified" if j["bids_verified"] else "bid_result_unverified_no_retry"
    j["finished_utc"]=now()
    save(j)
    need(j["bids_verified"] and j["bid_api_ack"],
         "Bid changes not fully confirmed; no automatic retry")

if __name__=="__main__":
    try:run()
    except Exception as exc:
        if OUT.exists():
            try:
                j=json.loads(OUT.read_text(encoding="utf-8"))
                if j.get("status")!="applied_verified":
                    j.update({"status":"blocked_or_partial_review_needed",
                        "error_type":type(exc).__name__,
                        "error":str(exc)[:300],"finished_utc":now()})
                    save(j)
            except Exception:pass
        print("DIRECT_SPEND_CONTROL_ERROR",type(exc).__name__,str(exc)[:300],file=sys.stderr)
        sys.exit(1)
