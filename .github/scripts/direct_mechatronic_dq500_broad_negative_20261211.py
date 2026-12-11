"""Owner-approved exclusion for mechatronic DQ500 searches in four active LEOPARTS DQ200 ad groups.
Purpose: DQ500 mechatronic is a different gearbox and not an intended product in DQ200 ads.
Only edit AdGroups.NegativeKeywords; preserve campaigns, bids, budget, keys, ads, goals, feed.
Safe write journal + live readback; never retry an ambiguous write.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import json, os, re, sys, subprocess

ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_owner_semantics_cleanup_20261203 as previous
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save, phrases, stable

CID=716316525
OUT=ROOT/"data/direct_mechatronic_dq500_broad_negative_20261211_result.json"
TERMS=("мехатроник dq500",)
GROUPS={
  5826171512:"DQ200 | Мехатроники без платы | Поиск",
  5826183946:"DQ200 | Мехатроники с платой | Поиск",
  5826320196:"Название: DQ200 | Электронные платы | Поиск.",
  5828476541:"DQ200 | Мехатроники общий запрос | Поиск",
}

def need(ok,msg):
    if not ok: raise RuntimeError(msg)

def now():
    return datetime.now(timezone.utc).isoformat()

def canon(x):
    return tuple(sorted(previous.tokens(x)))

def write_receipt(j):
    j["updated_utc"]=now()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=165)
    print("DIRECT_MECH_DQ500_BROAD",
          json.dumps({k:j.get(k) for k in ("status","phrases_added","api_acknowledged","all_verified","error")},
                     ensure_ascii=False),flush=True)

def snap():
    s=previous.read_scope()
    need(s["campaign"]["Id"]==CID and s["campaign"]["State"]=="ON",
         "Unexpected campaign")
    need(len(s["groups"])==6 and len(s["ads"])==8
         and len(s["keywords"])==272 and len(phrases(s["campaign"]))==700,
         "Live inventory drift: fail closed")
    return s

def plan(s):
    need(TERMS==("мехатроник dq500",)
         and all(previous.tokens(x)==["мехатроник","dq500"] for x in TERMS),
         "Must use only unquoted mechatronic DQ500 phrase")
    groups={g["Id"]:g for g in s["groups"]}
    need(set(GROUPS)<=set(groups),"Missing active group")
    other=set(groups)-set(GROUPS)
    need(other=={5828501772,5828501773},"Unexpected two inactive groups")
    manual={gid:[k["Keyword"] for k in s["keywords"] if k["AdGroupId"]==gid
        and k["State"]=="ON" and k["Keyword"]!="---autotargeting"]
        for gid in GROUPS}
    updates=[]
    already=[]
    for gid,name in GROUPS.items():
        g=groups[gid]
        need(g["Name"]==name and g["CampaignId"]==CID
             and g["Status"]=="ACCEPTED","Group identity drift")
        old=phrases(g)
        need(len(old)==len(set(old)),"Existing group negatives repeated")
        existing={canon(x) for x in old}
        new=[]
        for t in TERMS:
            # Protect manual commercial phrases from unintentional collision.
            overlaps=[x for x in previous.PROTECTED+manual[gid]
                      if all(Counter(previous.tokens(x))[word]>=count for word,count in Counter(previous.tokens(t)).items())]
            need(not overlaps,"Commercial-key conflict: "+str(overlaps[:5]))
            if canon(t) in existing: already.append({"group_id":gid,"negative":t})
            else: new.append(t)
        want=old+new
        need(len(want)<=250 and
             sum(len(re.sub(r'[\s+!"-]','',x)) for x in want)<3900,
             "Group negative phrase limit exceeded")
        need(len({canon(x) for x in want})==len(want),
             "Canonical group negative duplication")
        if new:
            updates.append({"Id":gid,"NegativeKeywords":{"Items":want}})
    return updates,already

def validate(before,after):
    b={g["Id"]:g for g in before["groups"]}
    a={g["Id"]:g for g in after["groups"]}
    need(set(b)==set(a),"Group IDs changed")
    results={}
    for gid in b:
        bg=previous.normalized_group(b[gid])
        ag=previous.normalized_group(a[gid])
        old=bg.pop("NegativeKeywords",{}).get("Items",[])
        new=ag.pop("NegativeKeywords",{}).get("Items",[])
        expected=Counter(canon(x) for x in old)
        if gid in GROUPS:
            for t in TERMS: expected[canon(t)]=max(expected[canon(t)],1)
        actual=Counter(canon(x) for x in new)
        unquoted=all(sum(canon(x)==canon(t) and
                          x.strip()==t for x in new)==1 for t in TERMS) if gid in GROUPS else True
        results[str(gid)]={
            "name":b[gid]["Name"],
            "other_fields_unchanged":bg==ag,
            "expected_negative_set":actual==expected,
            "broad_dq500_negative_present":unquoted,
            "before_count":len(old),"after_count":len(new),
            "new_negatives":[x for x in new if canon(x) not in {canon(y) for y in old}],
        }
    campaign_ok=stable(before["campaign"])==stable(after["campaign"])
    ads_ok=stable(before["ads"])==stable(after["ads"])
    keys_ok=stable(before["keywords"])==stable(after["keywords"])
    verified=campaign_ok and ads_ok and keys_ok and all(
        v["other_fields_unchanged"] and v["expected_negative_set"]
          and v["broad_dq500_negative_present"] for v in results.values())
    return {"all_verified":verified,"campaign_unchanged":campaign_ok,
            "ads_unchanged":ads_ok,"keywords_unchanged":keys_ok,
            "groups":results}

def main():
    need(os.environ.get("GITHUB_REF")=="refs/heads/main","Only main branch allowed")
    need(not OUT.exists(),"Existing operation journal; never replay")
    before=snap()
    updates,already=plan(before)
    count=sum(len(g["NegativeKeywords"]["Items"])-
              len(phrases(next(x for x in before["groups"] if x["Id"]==g["Id"])))
              for g in updates)
    need(count+len(already)==len(TERMS)*len(GROUPS),"Unexpected target count")
    j={
      "operation":"LEOPARTS_DIRECT_MECH_DQ500_BROAD_20261211",
      "user_intent":"исключи еще мехатроник dq500 просто",
      "campaign_id":CID,"target_groups":GROUPS,"terms":list(TERMS),
      "status":"preflight_ready","attempted_write":False,
      "api_acknowledged":False,"phrases_added":count,
      "already_present":already,"started_utc":now(),"baseline":before,
      "planned_changes":updates,
    }
    write_receipt(j)
    fresh=snap()
    need(previous.digest(stable(fresh))==previous.digest(stable(before)),
         "Settings changed between snapshot and write")
    if updates:
        need({v["Id"] for v in updates}<=set(GROUPS) and
          all(set(v)=={"Id","NegativeKeywords"} and
              set(v["NegativeKeywords"])=={"Items"} for v in updates),
              "Unexpected write scope")
        j.update(status="write_intent",attempted_write=True)
        write_receipt(j)
        writer.UPDATE,writer.SENT={"AdGroups":updates},False
        try:
            response=writer.api("adgroups","update",{"AdGroups":updates})
            res=response.get("UpdateResults")
            j["api_result"]=response
            j["api_acknowledged"]=(isinstance(res,list) and
              len(res)==len(updates) and
              {x.get("Id") for x in res}=={x["Id"] for x in updates}
              and all(not x.get("Errors") for x in res))
        except Exception as e:
            j["write_error_type"]=type(e).__name__
            j["write_error"]=str(e)[:280]
    else:j["api_acknowledged"]=True
    after=snap()
    checks=validate(before,after)
    j.update(readback=checks,all_verified=checks["all_verified"] and
             j["api_acknowledged"],
             status=("applied_verified" if checks["all_verified"] and
                     j["api_acknowledged"] else "unverified_no_retry"),
             finished_utc=now())
    write_receipt(j)
    need(j["all_verified"],"API write/readback unverified. Do not retry automatically")

if __name__=="__main__":
    try: main()
    except Exception as e:
        if OUT.exists():
            j=json.loads(OUT.read_text(encoding="utf-8"))
            if j.get("status")!="applied_verified":
                j.update(status="blocked_or_unverified",error_type=type(e).__name__,
                         error=str(e)[:320],finished_utc=now())
                try:write_receipt(j)
                except Exception:atomic_save(OUT,j)
        print("DQ500_NEGATIVE_ERROR",type(e).__name__,str(e)[:320],file=sys.stderr)
        sys.exit(1)
