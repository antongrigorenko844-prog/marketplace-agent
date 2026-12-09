"""Five owner-approved precise negatives for Yandex Direct LEOPARTS, Dec 9 evening 2026.

Exactly one conditional write: NegativeKeywords of three known ad groups.
Preserves all campaign settings, keywords, bidding, ads, budget, goals and
the two disabled ads (hydroplate and sleeve). Never retries an ambiguous write.
Validates API normalization of ! / + word operators in the final readback.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / ".github/scripts"))
import direct_owner_semantics_cleanup_20261203 as previous
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save, phrases, stable

CID = 716316525
OUT = ROOT / "data/direct_five_negatives_20261209_evening_result.json"
EVIDENCE = ROOT / "data/direct_semantics_20261202_live.json"
GROUPS = {
    5826183946: "DQ200 | Мехатроники с платой | Поиск",
    5826320196: "Название: DQ200 | Электронные платы | Поиск.",
    5828476541: "DQ200 | Мехатроники общий запрос | Поиск",
}
# Exact observed query; scoped group; exact quoted negative except one
# deliberately narrow 6-word subset of an 8-word informational query.
ROWS = (
    (5826183946, "авторазбор в уфе", '"авторазбор в уфе"', 80.21),
    (5826183946, "мехатроник на дсг 6 купить в москве",
     '"мехатроник на дсг 6 купить в москве"', 61.72),
    (5826183946, "любые запчасти на машину и их стоимость",
     '"любые запчасти на машину и их стоимость"', 22.35),
    (5826320196, "распиновка схема платы мехатроник dq200",
     '"распиновка схема платы мехатроник dq200"', 33.60),
    (5828476541, "замена мехатроника dsg 7 цена",
     '"замена мехатроника dsg 7 цена"', 39.94),
)

def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def now():
    return datetime.now(timezone.utc).isoformat()

def canon(phrase):
    # Direct may normalize "как", "на", "в" as mandatory stopwords (!как,
    # !на, !в) in the returned negative, and may reorder items.
    return tuple(sorted(previous.tokens(phrase)))

def count_contains(needle, haystack):
    a, b = Counter(previous.tokens(needle)), Counter(previous.tokens(haystack))
    return all(b[k] >= n for k, n in a.items())

def read_audit():
    d = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    require(d.get("campaign_id") == CID and d.get("mode") == "read_only"
            and d.get("status") == "complete" and d.get("errors") == {},
            "A complete read-only campaign audit is required")
    require(d.get("dates_msk", {}).get("to") == "2026-12-09"
            and str(d.get("checked_utc", "")).startswith("2026-12-09"),
            "Approved data must be from December 9")
    s = d["sections"]["search_queries"]["result"]
    require(s.get("coverage_complete") and not s.get("errors"),
            "Incomplete paid search query evidence")
    require(len(ROWS) == 5 and len({(g, q) for g,q,n,c in ROWS}) == 5,
            "Expected five distinct reviewed queries")
    rows=[]
    for gid, q, negative, cost in ROWS:
        matches = [x for x in s["most_expensive_queries"] if x["query"] == q
                   and str(x.get("group_id")) == str(gid)]
        require(len(matches) == 1, "Paid query not found in exact ad group: " + q)
        row=matches[0]
        require(abs(float(row.get("cost_rub") or 0) - cost) < .011
                and int(row.get("clicks") or 0) > 0
                and float(row.get("conversions_reported") or 0) == 0,
                "Paid query costs/conversions drifted: " + q)
        pieces=previous.tokens(negative)
        require(3 <= len(pieces) <= 7 and all(x for x in pieces),
                "Negative exceeds length or is overly broad: " + negative)
        quoted=negative.startswith('"') and negative.endswith('"')
        require(negative.count('"') == (2 if quoted else 0),
                "Unexpected quotation operators")
        require((canon(negative) == canon(q)) if quoted
                else count_contains(negative,q),
                "Proposed negative no longer matches the paid query")
        rows.append({"group_id":gid, "query":q, "negative":negative,
                     "cost_rub":cost, "dates":row.get("dates",[])})
    require(round(sum(x["cost_rub"] for x in rows),2) == 237.82,
            "Reviewed total spend changed")
    return rows, d["checked_utc"]

def snapshot():
    x = previous.read_scope()
    require(x["campaign"]["Id"] == CID
            and x["campaign"]["State"] == "ON"
            and len(x["groups"]) == 6 and len(x["ads"]) == 8
            and len(x["keywords"]) == 272,
            "Campaign inventory drifted")
    require(len(phrases(x["campaign"])) == 700,
            "Campaign-negative inventory drifted")
    return x

def guard_groups(before, evidence):
    groups={g["Id"]:g for g in before["groups"]}
    require(set(GROUPS) <= set(groups), "Target group missing")
    require(len({(g, n) for g,q,n,c in ROWS}) == 5,
            "Duplicate owner negative scope")
    updates=[]
    already=[]
    for gid, name in GROUPS.items():
        g=groups[gid]
        require(g["CampaignId"] == CID and g["Name"] == name,
                "Ad group name or identity drift")
        old=phrases(g)
        require(len(old) == len(set(old)), "Duplicate current negatives")
        mine=[r["negative"] for r in evidence if r["group_id"] == gid]
        require(len(mine) == (3 if gid == 5826183946 else 1),
                "Unapproved ad-group allocation")
        manual=[k["Keyword"] for k in before["keywords"]
                if k["AdGroupId"] == gid and k["State"] == "ON"
                and k["Keyword"] != "---autotargeting"]
        for negative in mine:
            for v in previous.PROTECTED + manual:
                conflict=(canon(negative) == canon(v)) if negative.startswith('"') else count_contains(negative,v)
                require(not conflict,
                        "Negative collides with protected commercial keyword " + negative)
        existing_by_canon = {canon(n) for n in old}
        additions=[]
        for negative in mine:
            if canon(negative) in existing_by_canon:
                already.append({"group_id":gid,"negative":negative})
            else:
                additions.append(negative)
        require(len({canon(x) for x in additions}) == len(additions),
                "Duplicate normalized negative")
        desired=old + additions
        require(len(desired) <= 250
                and sum(len(re.sub(r'[\s\+\!\-\"]','',z)) for z in desired) < 3900,
                "Group negative count or character limit")
        if additions:
            updates.append({"Id":gid,"NegativeKeywords":{"Items":desired}})
    return updates,already

def verify(b,a,evidence):
    bgs={g["Id"]:g for g in b["groups"]}
    ags={g["Id"]:g for g in a["groups"]}
    require(set(ags)==set(bgs),"Group identity changed")
    required=defaultdict(list)
    for r in evidence:
        required[r["group_id"]].append(r["negative"])
    details={}
    for gid in bgs:
        current=a_group=ags[gid]
        before_group=bgs[gid]
        # No changes to name, region, status, targeting, tracking, etc.
        l=previous.normalized_group(before_group);r=previous.normalized_group(current)
        oldn=l.pop("NegativeKeywords",{}).get("Items",[])
        newn=r.pop("NegativeKeywords",{}).get("Items",[])
        other_fields_ok=(l==r)
        need=Counter(canon(n) for n in required.get(gid,[]))
        old=Counter(canon(n) for n in oldn)
        expected=old + (need-old)
        current_count=Counter(canon(n) for n in newn)
        details[str(gid)]={
            "name":before_group["Name"],
            "other_fields_unchanged":other_fields_ok,
            "expected_canonical_negative_set":(current_count == expected),
            "old_negative_count":len(oldn),
            "new_negative_count":len(newn),
            "required_present":all(current_count[canon(n)]>=1
                                   for n in required.get(gid,[])),
            "normalized_changes":[n for n in newn if n not in oldn][:12],
        }
    same_campaign=(stable(b["campaign"])==stable(a["campaign"]))
    same_ads=(stable(b["ads"])==stable(a["ads"]))
    same_keywords=(stable(b["keywords"])==stable(a["keywords"]))
    ok=(same_campaign and same_ads and same_keywords
        and all(v["other_fields_unchanged"]
                and v["expected_canonical_negative_set"]
                and v["required_present"] for v in details.values()))
    return {"all_verified":ok,"campaign_unchanged":same_campaign,
            "ads_unchanged":same_ads,"keywords_unchanged":same_keywords,
            "by_group":details,"five_present":all(details[str(gid)]["required_present"]
                                  for gid in GROUPS)}

def persist(j):
    j["updated_utc"]=now()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],
                   check=True,timeout=165)
    print("DIRECT_5_RESULT",
          json.dumps({k:j.get(k) for k in ("status","phrases_added",
                     "api_acknowledged","all_five_verified","error")},
                     ensure_ascii=False),flush=True)

def run():
    require(os.environ.get("GITHUB_REF") == "refs/heads/main","Main branch only")
    evidence, stamp=read_audit()
    if OUT.exists():
        prior=json.loads(OUT.read_text(encoding="utf-8"))
        require(prior.get("operation")=="LEOPARTS_DIRECT_FIVE_20261209_EVENING",
                "Unexpected prior journal")
        require("baseline" in prior and "evidence" in prior,
                "Prior write incomplete; never blindly replay")
        fresh=snapshot()
        check=verify(prior["baseline"],fresh,prior["evidence"])
        prior["readback"]=check
        prior["all_five_verified"]=check["all_verified"] and prior.get("api_acknowledged")
        prior["status"]="applied_verified" if prior["all_five_verified"] else "prior_attempt_unverified_no_retry"
        persist(prior)
        require(prior["all_five_verified"],"Unverified prior write: no retry")
        return
    baseline=snapshot()
    updates,already=guard_groups(baseline,evidence)
    j={
        "operation":"LEOPARTS_DIRECT_FIVE_20261209_EVENING",
        "owner_approved":True,
        "approval_text":"ну чисть — пять точных нецелевых фраз после вечерней проверки 9 декабря 2026",
        "campaign_id":CID,"audit_at":stamp,"started_utc":now(),
        "status":"preflight_ready","attempted_write":False,
        "api_acknowledged":False,
        "historical_waste_rub":237.82,
        "evidence":evidence,
        "baseline":baseline,
        "planned_changes":updates,
        "already_present":already,
        "phrases_added":sum(len(row["NegativeKeywords"]["Items"])-
            len(phrases(next(g for g in baseline["groups"] if g["Id"]==row["Id"])))
            for row in updates),
    }
    require(j["phrases_added"] + len(already) == 5,"Five-target scope mismatch")
    persist(j)
    current=snapshot()
    require(previous.digest(stable(current))==previous.digest(stable(baseline)),
            "Settings changed between preflight and write; do not overwrite")
    if updates:
        require({x["Id"] for x in updates} <= set(GROUPS)
                and {x["Id"] for x in updates} == set(GROUPS),
                "Updated group scope differs from owner approval")
        data={"AdGroups":updates}
        require(set(data)=={"AdGroups"} and all(
                set(x)=={"Id","NegativeKeywords"}
                and set(x["NegativeKeywords"])=={"Items"} for x in updates),
                "Unexpected fields in write request")
        j.update(status="write_intent",attempted_write=True)
        persist(j)
        writer.UPDATE,writer.SENT=data,False
        try:
            response=writer.api("adgroups","update",data)
            result=response.get("UpdateResults")
            j["api_result"]=response
            j["api_acknowledged"]=(isinstance(result,list)
                and len(result)==len(updates)
                and {x.get("Id") for x in result}==set(GROUPS)
                and all(not x.get("Errors") for x in result))
        except Exception as exc:
            j["write_error_type"]=type(exc).__name__
            j["write_error"]=str(exc)[:240]
    else:
        j["api_acknowledged"]=True
    fresh=snapshot()
    v=verify(baseline,fresh,evidence)
    j.update(readback=v,all_five_verified=v["all_verified"] and j["api_acknowledged"],
             status="applied_verified" if v["all_verified"] and j["api_acknowledged"]
                    else "readback_unverified_no_retry",
             completed_utc=now())
    persist(j)
    require(j["all_five_verified"],
            "Direct API accepted request but five exclusions not all verified")

if __name__=="__main__":
    try:
        run()
    except Exception as exc:
        if OUT.exists():
            j=json.loads(OUT.read_text(encoding="utf-8"))
            if j.get("status")!="applied_verified":
                j.update(status="blocked_or_unverified",
                         error_type=type(exc).__name__,
                         error=str(exc)[:320],completed_utc=now())
                try:persist(j)
                except Exception:atomic_save(OUT,j)
        print("DIRECT_5_ERROR",type(exc).__name__,str(exc)[:320],file=sys.stderr)
        sys.exit(1)
