"""Append exactly three owner-approved campaign-level negatives to 716316525.
No group, ad, key, bid, strategy, budget, goal or feed writes. No automatic retry.
"""
import copy, json, os, subprocess, sys
from pathlib import Path
from datetime import datetime, timezone
from direct_mass_negatives_apply_20261120 import Client, phrases, stable, atomic_save
from direct_semantics_narrow_20261130 import snapshot, update_campaign, fingerprint, PROTECTED_EXTRA
from direct_semantic_filter_20261124 import overlap, cost, tokens, PROTECTED

CID = 716316525
TERMS = ['"куплю платы"', '"клонирование платы 0am"', '"шкода йети мехатроник что это"']
SOURCE = Path("data/direct_traffic_quality/2026-11-30-46477682641/query_goals.json")
PREVIOUS = Path("data/direct_semantics_20261130/targeted_negatives.json")
JOURNAL = Path("data/direct_semantics_20261201/three_campaign_negatives.json")
OBSERVED = [
    ("2026-11-29", 5826320196, "куплю платы"),
    ("2026-11-30", 5826320196, "клонирование платы 0am"),
    ("2026-11-29", 5828476541, "шкода йети мехатроник что это"),
]
KEEP = PROTECTED + PROTECTED_EXTRA + [
    "гидроаккумулятор мехатроник дсг 7 усиленный",
    "куплю плату мехатроника dq200",
    "купить плату мехатроника 0am927769f",
    "плата 0am с клонированием купить",
    "мехатроник шкода йети купить",
    "как снимается мехатроник ауди а3",
    "ошибка p17bf фольксваген dsg",
]
def require(ok, msg):
    if not ok: raise RuntimeError(msg)
def stamp(): return datetime.now(timezone.utc).isoformat()
def protected(s):
    d = copy.deepcopy(s)
    d["campaign"].pop("NegativeKeywords", None)
    return stable(d)
def save(doc):
    doc["updated_utc"] = stamp()
    atomic_save(JOURNAL, doc)
    subprocess.run(["bash", ".github/scripts/save_data.sh", str(JOURNAL)], check=True, timeout=160)
    print("THREE_CAMPAIGN_NEGATIVES", doc["status"], flush=True)
def evidence():
    d = json.loads(SOURCE.read_text(encoding="utf-8"))
    out = []
    for date, gid, q in OBSERVED:
        rows = [x for x in d["rows"] if x.get("Date")==date and x.get("Query")==q and str(x.get("AdGroupId"))==str(gid)]
        require(len(rows)==1, "Missing unique paid query: "+q)
        x = rows[0]
        require(int(x["Clicks"])>0 and float(x["Cost"])>0, "No paid clicks: "+q)
        require(all(v in (None,"--","0","0.00",0) for k,v in x.items() if k.startswith("Conversions_")), "Attribution changed: "+q)
        out.append({"date":date, "group_id":gid, "query":q, "clicks":int(x["Clicks"]), "cost_rub":float(x["Cost"])})
    return out
def main():
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main only")
    require(not JOURNAL.exists(),"Operation journal exists: never reapply")
    api=Client("apply")
    before=snapshot(api)
    old=phrases(before["campaign"])
    previous=json.loads(PREVIOUS.read_text(encoding="utf-8"))
    require(len(old)==697 and set(old)==set(previous["target"]["campaign"]), "Campaign negative baseline drift")
    require(not set(TERMS)&set(old),"Requested term already exists")
    require(all(len(tokens(p))<=7 and p.startswith('"') and p.endswith('"') for p in TERMS),"Invalid exact phrase")
    manual=[k["Keyword"] for k in before["keywords"] if k["Keyword"]!="---autotargeting"]
    for p in TERMS:
        collisions=[q for q in manual+KEEP if overlap(p,q)]
        require(not collisions,"Protected phrase collision: "+p+" / "+str(collisions[:5]))
    desired=old+TERMS
    require(cost(desired)<19000,"Campaign negative limit")
    doc={"operation":"LEOPARTS_20261201_THREE_CAMPAIGN_NEGATIVES","campaign_id":CID,
         "owner_approved":True,"status":"checked_ready","started_utc":stamp(),
         "scope":"campaign","additions":TERMS,"before_count":len(old),
         "target_count":len(desired),"before":old,"target":desired,
         "protected_hash":fingerprint(protected(before)),"observed_paid":evidence(),
         "manual_checked":len(manual),"excluded_hydroaccumulator":False,
         "direct_writes_verified":0}
    save(doc)
    current=snapshot(api)
    require(set(phrases(current["campaign"]))==set(old) and protected(current)==protected(before),"Concurrent change before write")
    doc["status"]="write_intent_persisted"
    save(doc)
    try:
        doc["api_result"]=update_campaign(api,desired)
    except Exception as exc:
        doc["api_error"]=str(exc)[:300]
    try:
        after=snapshot(api)
        actual=phrases(after["campaign"])
        same=protected(after)==protected(before)
        exact=set(actual)==set(desired) and len(actual)==len(desired)
        doc["readback"]={"count":len(actual),"all_three_present":set(TERMS)<=set(actual),
             "all_previous_retained":set(old)<=set(actual),"added":sorted(set(actual)-set(old)),
             "removed":sorted(set(old)-set(actual)), "exact_expected_set":exact,
             "all_other_fields_unchanged":same,
             "groups_unchanged":stable(after["groups"])==stable(before["groups"]),
             "ads_unchanged":stable(after["ads"])==stable(before["ads"]),
             "keywords_unchanged":stable(after["keywords"])==stable(before["keywords"]),
             "hydroaccumulator_not_added":not any("гидроаккумулятор" in p for p in set(actual)-set(old))}
        doc["status"]="applied_verified" if same and exact else "unverified_do_not_retry"
        doc["direct_writes_verified"]=int(same and exact)
    except Exception as exc:
        doc["status"]="readback_failed_do_not_retry"
        doc["readback_error"]=str(exc)[:300]
    doc["finished_utc"]=stamp()
    save(doc)
    if doc["status"]!="applied_verified": raise SystemExit(1)
if __name__=="__main__": main()
