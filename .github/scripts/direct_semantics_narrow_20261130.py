"""Owner-approved scoped Direct negatives, with a separate dry-run and no blind writes.
Only campaigns.NegativeKeywords and one group's NegativeKeywords can be modified.
"""
import argparse
from copy import deepcopy
import json, os, re, sys, subprocess, hashlib
from pathlib import Path
from direct_mass_negatives_apply_20261120 import (
    Client, campaign_read, GROUP_GET, ADS_GET, phrases, stable, atomic_save, now, CID
)
import direct_preflight_20261120 as reader
import direct_two_groups_parts_negatives_20261122 as group_writer
from direct_semantic_filter_20261124 import tokens, overlap, cost, PROTECTED

CAMPAIGN_TERMS = [
    '"магазин детали машин нижний тагил"',
    "dq250 мехатроник",
    "мпс дст450",
]
GID = 5828476541
GROUP_TERMS = [
    "+какое масло лить +в мехатроник",
    "сколько стоит масло +в мехатроник",
    "какое заливается масло +в мехатроник",
    "febi масло +в мехатроник",
]
FILE = Path("data/direct_semantics_20261130/targeted_negatives.json")
CAMPAIGN_COUNT_MIN = 694
PROTECTED_EXTRA = [
    "купить мехатроник dq200 без платы",
    "мехатроник dsg7 dq200 с платой купить",
    "мехатроник dsg 7 dq200 купить",
    "купить плату мехатроника dq200",
    "плата 0am927769d купить",
    "прокладки мехатроника dsg 7 dq200",
    "ремкомплект мехатроника dq200",
    "мехатроник dq200 купить с доставкой",
    "набор прокладок платы dq200",
    "мехатроник dsg7 с гарантией",
    "запчасти для ремонта мехатроника dq200",
    "гидроаккумулятор мехатроника dq200 купить",
    "dq250 или dq200 сравнение",
]

def require(ok, message):
    if not ok: raise RuntimeError(message)

def serialize(obj):
    return json.dumps(stable(obj),sort_keys=True,ensure_ascii=False,separators=(",",":"))

def fingerprint(obj):
    return hashlib.sha256(serialize(obj).encode("utf-8")).hexdigest()

def checkpoint(doc, durable=True):
    atomic_save(FILE,doc)
    if durable:
        subprocess.run(["bash",".github/scripts/save_data.sh",str(FILE)],check=True,timeout=160)

def snapshot(api):
    c=campaign_read(api)
    data=api("adgroups","get",GROUP_GET)
    groups=sorted(data.get("AdGroups",[]),key=lambda g:g["Id"])
    ads_result=api("ads","get",ADS_GET)
    ads=sorted(ads_result.get("Ads",[]),key=lambda a:a["Id"])
    keys=sorted(reader.keywords(),key=lambda x:x["Id"])
    require(not data.get("LimitedBy") and not ads_result.get("LimitedBy"),"Unexpected pagination")
    require(len(groups)==6 and len(ads)==8 and len(keys)==272,"Campaign inventory changed")
    require(c.get("Id")==CID and c.get("Type")=="UNIFIED_CAMPAIGN" and c.get("State")=="ON" and c.get("Name")==reader.NAME,"Campaign identity changed")
    require(all(x.get("CampaignId")==CID for x in groups+ads+keys),"Cross-campaign data")
    require(sum(k["Keyword"]!="---autotargeting" for k in keys)==266,"Manual keyword inventory drift")
    require(len([g for g in groups if g["Id"]==GID and g["Name"]=="DQ200 | Мехатроники общий запрос | Поиск"])==1,"General group identity changed")
    strategy=c["UnifiedCampaign"]["BiddingStrategy"]
    require(strategy["Search"]["BiddingStrategyType"]=="HIGHEST_POSITION" and strategy["Network"]["BiddingStrategyType"]=="SERVING_OFF" and strategy["Search"]["HighestPosition"]["WeeklySpendLimit"]==4000000000,"Budget or strategy drift")
    return {"campaign":c,"groups":groups,"ads":ads,"keywords":keys}

def group(s):
    return next(g for g in s["groups"] if g["Id"]==GID)

def negatives(s):
    return {"campaign":phrases(s["campaign"]),"group":phrases(group(s))}

def protected(s):
    d=deepcopy(s)
    d["campaign"].pop("NegativeKeywords",None)
    group(d).pop("NegativeKeywords",None)
    return stable(d)

def read_verify(actual, before, target):
    n=negatives(actual)
    return protected(actual)==protected(before) and all(set(n[k])==set(target[k]) and len(n[k])==len(target[k]) for k in ("campaign","group"))

def validate(s):
    old=negatives(s)
    require(len(old["campaign"])>=CAMPAIGN_COUNT_MIN,"Unexpected baseline campaign negatives")
    required=['"авито запчасти +для авто"','"контрактные коробки дсг"','"разборка запчастей б у"','"клонирование платы мехатроника dsg 7"']
    require(set(required)<=set(old["campaign"]),"Prior approved negatives missing")
    require("+какое масло заливать +в мехатроник" in old["group"],"Previously approved group rule missing")
    require(len(old["campaign"])==len(set(old["campaign"])) and len(old["group"])==len(set(old["group"])),"Duplicate negatives in source")
    manual=[k for k in s["keywords"] if k["Keyword"]!="---autotargeting"]
    protections=PROTECTED+PROTECTED_EXTRA
    checks={}
    additions={}
    for scope,items in (("campaign",CAMPAIGN_TERMS),("group",GROUP_TERMS)):
        selected=[k["Keyword"] for k in manual if scope=="campaign" or k["AdGroupId"]==GID]
        for phrase in items:
            require(1<=len(phrase.split())<=7,"Negative phrase exceeds Yandex 7-word limit: "+phrase)
            require(1<=len(tokens(phrase))<=7,"Tokenized negative phrase exceeds limit: "+phrase)
            collisions=[q for q in selected+protections if overlap(phrase,q)]
            require(not collisions,"Manual key / buyer intent collision: "+phrase+" : "+str(collisions[:3]))
        additions[scope]=[x for x in items if x not in old[scope]]
        candidate=old[scope]+additions[scope]
        cap=19000 if scope=="campaign" else 4000
        require(cost(candidate)<=cap,"Negative length exceeds reserved limit: "+scope)
        checks[scope]={"before_count":len(old[scope]),"additional":additions[scope],"after_count":len(candidate),"bytes_estimate":cost(candidate),"manual_checked":len(selected)}
    return old,additions,checks

def update_campaign(api,values):
    req={"Campaigns":[{"Id":CID,"NegativeKeywords":{"Items":values}}]}
    api.allowed_update=req
    r=api("campaigns","update",req)
    rows=r.get("UpdateResults")
    require(isinstance(rows,list) and len(rows)==1,"Campaign update result missing, keys "+str(sorted(r.keys())))
    x=rows[0]
    require(x.get("Id")==CID,"Unexpected campaign result ID")
    require(not x.get("Errors"),"Campaign update error codes: "+str([z.get("Code") for z in x.get("Errors",[])]))
    return {"result_id":x["Id"],"warnings":[z.get("Code") for z in x.get("Warnings",[])]}

def update_group(values):
    req={"AdGroups":[{"Id":GID,"NegativeKeywords":{"Items":values}}]}
    group_writer.UPDATE=req
    r=group_writer.api("adgroups","update",req)
    rows=r.get("UpdateResults")
    require(isinstance(rows,list) and len(rows)==1,"Group update result missing, keys "+str(sorted(r.keys())))
    x=rows[0]
    require(x.get("Id")==GID,"Unexpected group result ID")
    require(not x.get("Errors"),"Group update error codes: "+str([z.get("Code") for z in x.get("Errors",[])]))
    return {"result_id":x["Id"],"warnings":[z.get("Code") for z in x.get("Warnings",[])]}

def run(mode):
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main branch only")
    api=Client("apply" if mode=="apply" else "check")
    initial=snapshot(api)
    old,additions,checks=validate(initial)
    if mode=="check":
        doc={"operation":"LEOPARTS_20261130_NARROW","mode":"check","status":"checked_ready",
             "campaign_id":CID,"group_id":GID,"checked_utc":now(),
             "old":old,"additions":additions,"checks":checks,
             "target":{key:old[key]+additions[key] for key in ("campaign","group")},
             "before_fingerprint":fingerprint(protected(initial)),
             "notes":"Only reviewed negative append. No ad, budget, bid, goal, key or price writes."}
        checkpoint(doc)
        print(json.dumps({"status":doc["status"],"checks":checks,"no_direct_writes":True},ensure_ascii=False))
        return 0
    if mode!="apply":raise RuntimeError("Unknown mode")
    require(FILE.exists(),"Dry-run journal missing")
    doc=json.loads(FILE.read_text(encoding="utf-8"))
    require(doc.get("status")=="checked_ready" and doc.get("operation")=="LEOPARTS_20261130_NARROW","Previously checked dry run required")
    require(doc["old"]==old and doc["additions"]==additions and doc["before_fingerprint"]==fingerprint(protected(initial)),"Current data differs from reviewed state, no writes")
    target=doc["target"]
    doc.update(status="apply_prepared",mode="apply",owner_authorized=True,started_utc=now(),phases={},
               rollback_note="On failure, verify actual live negatives. Remove only additions already verified by this operation; preserve later changes.")
    checkpoint(doc)
    current=initial
    error=None
    for scope in ("campaign","group"):
        if not additions[scope]:
            doc["phases"][scope]={"status":"already_present"}
            continue
        before_scope=negatives(current)
        if not read_verify(snapshot(api),initial,before_scope):
            error="Concurrent modification before "+scope+"; no write"
            break
        phase={"status":"intent_recorded","attempted_at":now(),"scope":scope,
               "additions":additions[scope],"before_count":len(before_scope[scope]),"target_count":len(target[scope])}
        doc["phases"][scope]=phase
        checkpoint(doc)
        update_err=None
        try:
            phase["api_result"]=update_campaign(api,target[scope]) if scope=="campaign" else update_group(target[scope])
        except Exception as exc: update_err=str(exc)[:300];phase["api_error"]=update_err
        try:
            observed=snapshot(api)
            after=deepcopy(before_scope);after[scope]=target[scope]
            is_expected=read_verify(observed,initial,after)
            phase["readback"]={"expected":is_expected,"observed_count":len(negatives(observed)[scope]),
                               "new_present":{x:(x in negatives(observed)[scope]) for x in additions[scope]},
                               "protected_fields_unchanged":protected(observed)==protected(initial)}
            if not is_expected:
                error="After-write readback mismatch for "+scope+"; no blind retry"
                phase["status"]="unverified"
                current=observed
                checkpoint(doc)
                break
            phase["status"]="verified";phase["verified_at"]=now()
            current=observed
            checkpoint(doc)
        except Exception as exc:
            phase["status"]="readback_failed"
            error="After-write API readback failed for "+scope+": "+str(exc)[:150]
            checkpoint(doc)
            break
    if error:
        doc.update(status="blocked_or_partial",error=error,finished_utc=now())
        checkpoint(doc)
        print(json.dumps({"status":doc["status"],"error":error,"phases":{x:y.get("status") for x,y in doc["phases"].items()}},ensure_ascii=False))
        return 1
    verified=read_verify(snapshot(api),initial,target)
    doc.update(status="applied_verified" if verified else "final_unverified",
               final_verification={"all_terms_present":verified,"campaign_negative_count":len(negatives(current)["campaign"]),
                                   "general_group_negative_count":len(negatives(current)["group"]),
                                   "protected_fields_unchanged":protected(current)==protected(initial)},
               finished_utc=now())
    checkpoint(doc)
    print(json.dumps({"status":doc["status"],"verification":doc["final_verification"]},ensure_ascii=False))
    return 0 if verified else 1

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--mode",choices=("check","apply"),default="check")
    sys.exit(run(p.parse_args().mode))
