"""Exclude owner-approved informational Skoda Octavia mech query in LEOPARTS Direct.
One ad group's NegativeKeywords only, additive, no other state changes.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import json,sys,os,subprocess,re

ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_owner_semantics_cleanup_20261203 as previous
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save,phrases,stable

CID=716316525
GID=5828476541
NAME="DQ200 | Мехатроники общий запрос | Поиск"
QUERY="что такое мехатроник на шкода октавия а 7"
# <= 7 words; require both informational words; do not block commercial keywords.
NEG="!что !такое мехатроник шкода октавия"
OUT=ROOT/"data/direct_octa_information_negative_20261210_result.json"
AUDIT=ROOT/"data/direct_semantics_20261202_live.json"

def require(ok,msg):
    if not ok: raise RuntimeError(msg)
def stamp(): return datetime.now(timezone.utc).isoformat()
def canon(x): return tuple(sorted(previous.tokens(x)))
def save(j):
    j["updated_utc"]=stamp()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=165)
    print("DIRECT_OCTAVIA_INFO_RESULT",json.dumps({k:j.get(k) for k in
       ("status","api_acknowledged","all_verified","phrases_added","error")},ensure_ascii=False),flush=True)
def read_evidence():
    a=json.loads(AUDIT.read_text(encoding="utf-8"))
    require(a.get("campaign_id")==CID and a.get("mode")=="read_only"
        and a.get("status")=="complete" and not a.get("errors"),
        "Complete read-only Direct query audit required")
    require(a.get("dates_msk",{}).get("to")=="2026-12-10"
        and str(a.get("checked_utc","")).startswith("2026-12-10"),
        "Expected last 10 Dec audit")
    q=a["sections"]["search_queries"]["result"]
    require(q.get("coverage_complete") and not q.get("errors"),
       "Incomplete search query data")
    rows=[v for v in q["most_expensive_queries"] if
          v.get("query")==QUERY and str(v.get("group_id"))==str(GID)]
    require(len(rows)==1,"Expected one exact paid informational query")
    r=rows[0]
    require(abs(float(r["cost_rub"])-49.33)<.011
        and int(r.get("clicks") or 0)==1
        and float(r.get("conversions_reported") or 0)==0
        and "2026-12-10" in r.get("dates",[]),
        "Evidence does not match approved query")
    require(NEG.startswith("!что !такое ")
        and 2<=len(previous.tokens(NEG))<=7,
        "Negative exceeds limits or omits information qualifier")
    c=Counter(previous.tokens(QUERY))
    require(all(c[w]>=n for w,n in Counter(previous.tokens(NEG)).items()),
        "Negative must match observed query")
    return r,a["checked_utc"]
def snap():
    s=previous.read_scope()
    require(s["campaign"]["Id"]==CID
        and s["campaign"]["State"]=="ON"
        and len(s["groups"])==6
        and len(s["ads"])==8
        and len(s["keywords"])==272
        and len(phrases(s["campaign"]))==700,
        "Unexpected live campaign inventory")
    return s
def verify(b,a):
    bg={g["Id"]:g for g in b["groups"]}
    ag={g["Id"]:g for g in a["groups"]}
    require(set(bg)==set(ag),"Ad group IDs changed")
    details={}
    for id in bg:
        x=previous.normalized_group(bg[id])
        y=previous.normalized_group(ag[id])
        old=x.pop("NegativeKeywords",{}).get("Items",[])
        new=y.pop("NegativeKeywords",{}).get("Items",[])
        expected=Counter(canon(v) for v in old)
        if id==GID:expected[canon(NEG)]=max(1,expected[canon(NEG)])
        current=Counter(canon(v) for v in new)
        expected_operator=True
        if id==GID:
            matching=[v for v in new if canon(v)==canon(NEG)]
            expected_operator=(len(matching)==1 and
              "!что" in matching[0].split() and
              "!такое" in matching[0].split())
        details[str(id)]={"other_fields_unchanged":x==y,
            "negative_set_as_expected":current==expected,
            "information_operators_preserved":expected_operator,
            "before_count":len(old),"after_count":len(new),
            "added":[v for v in new if canon(v) not in {canon(z) for z in old}]}
    campaign_ok=stable(b["campaign"])==stable(a["campaign"])
    ads_ok=stable(b["ads"])==stable(a["ads"])
    keys_ok=stable(b["keywords"])==stable(a["keywords"])
    ok=campaign_ok and ads_ok and keys_ok and all(
        all(d[k] for k in ("other_fields_unchanged","negative_set_as_expected",
                         "information_operators_preserved"))
        for d in details.values())
    return {"all_verified":ok,"campaign_unchanged":campaign_ok,
      "ads_unchanged":ads_ok,"keywords_unchanged":keys_ok,"groups":details}
def main():
    require(os.environ.get("GITHUB_REF")=="refs/heads/main","Only main")
    require(not OUT.exists(),"Prior operation journal exists; never blindly replay")
    ev,audit_stamp=read_evidence()
    b=snap()
    groups={g["Id"]:g for g in b["groups"]}
    g=groups[GID]
    require(g["Name"]==NAME and g["CampaignId"]==CID and g["Status"]=="ACCEPTED",
      "Target group not recognized")
    old=phrases(g)
    require(len(old)==len(set(old)),"Existing negative duplicates")
    manual=[k["Keyword"] for k in b["keywords"] if k["AdGroupId"]==GID
            and k["State"]=="ON" and k["Keyword"]!="---autotargeting"]
    buyer_keywords=previous.PROTECTED+manual
    negwords=Counter(previous.tokens(NEG))
    conflict=[x for x in buyer_keywords if all(
       Counter(previous.tokens(x))[word]>=count for word,count in negwords.items())]
    require(not conflict,"Negative blocks commercial keywords: "+str(conflict[:3]))
    is_present=canon(NEG) in {canon(x) for x in old}
    desired=old if is_present else old+[NEG]
    require(len(desired)<=250 and
       sum(len(re.sub(r'[\s+!"-]','',x)) for x in desired)<3900,
       "Negative group limit exceeded")
    updates=[] if is_present else [{"Id":GID,"NegativeKeywords":{"Items":desired}}]
    j={"operation":"DIRECT_OCTAVIA_INFO_20261210","campaign_id":CID,
        "owner_approval":"исключай","audit_at":audit_stamp,"query":ev,
        "informational_negative":NEG,"target_adgroup_id":GID,
        "started_utc":stamp(),"status":"preflight_ready","attempted_write":False,
        "api_acknowledged":False,"phrases_added":len(updates),
        "baseline":b,"planned_changes":updates}
    save(j)
    live=snap()
    require(previous.digest(stable(live))==previous.digest(stable(b)),
       "Campaign changed before write; no overwrite")
    if updates:
        require(len(updates)==1 and set(updates[0])=={"Id","NegativeKeywords"}
          and updates[0]["Id"]==GID,"Invalid scope")
        j.update(status="write_intent",attempted_write=True)
        save(j)
        writer.UPDATE,writer.SENT={"AdGroups":updates},False
        try:
            result=writer.api("adgroups","update",{"AdGroups":updates})
            rr=result.get("UpdateResults")
            j["api_result"]=result
            j["api_acknowledged"]=isinstance(rr,list) and len(rr)==1 and \
              rr[0].get("Id")==GID and not rr[0].get("Errors")
        except Exception as e:
            j["write_error_type"]=type(e).__name__
            j["write_error"]=str(e)[:320]
    else: j["api_acknowledged"]=True
    a=snap()
    v=verify(b,a)
    j.update(readback=v,
      all_verified=bool(v["all_verified"] and j["api_acknowledged"]),
      status="applied_verified" if v["all_verified"] and j["api_acknowledged"]
              else "readback_unverified_no_retry",finished_utc=stamp())
    save(j)
    require(j["all_verified"],"Result not fully verified; no retries")

if __name__=="__main__":
    try:main()
    except Exception as e:
        if OUT.exists():
            j=json.loads(OUT.read_text(encoding="utf-8"))
            if j.get("status")!="applied_verified":
                j.update(status="blocked_or_unverified",error_type=type(e).__name__,
                         error=str(e)[:320],finished_utc=stamp())
                try:save(j)
                except Exception:atomic_save(OUT,j)
        print("DIRECT_OCTAVIA_INFO_ERROR",type(e).__name__,str(e)[:320],file=sys.stderr)
        sys.exit(1)
