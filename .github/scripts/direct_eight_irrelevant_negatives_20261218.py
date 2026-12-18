"""Owner-authorized LEOPARTS Direct targeted negative exclusions, 18 Dec 2026.

One guarded batch update to the NegativeKeywords field of four active DQ200
ad groups, preserving campaign, keywords, bids, ads, budget and two dormant
groups. Do not retry if an API response is ambiguous. Read back all fields.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import json, os, re, subprocess, sys

ROOT=Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_owner_semantics_cleanup_20261203 as prev
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save, phrases, stable

CID=716316525
OUT=ROOT/"data/direct_20261218_owner_eight_negatives_result.json"
GROUPS={
    5826171512:"DQ200 | Мехатроники без платы | Поиск",
    5826183946:"DQ200 | Мехатроники с платой | Поиск",
    5826320196:"Название: DQ200 | Электронные платы | Поиск.",
    5828476541:"DQ200 | Мехатроники общий запрос | Поиск",
}
NEGATIVES=(
    '"ozon автозапчасти"',
    '"ремонт dsg фольксваген"',
    '"запчасти по vin смоленск"',
    '"контрактная коробка dsg 7 dq200 владивосток"',
    '"гидротрансформатор dq200"',
    '"ремонт платы мехатроника dsg 7 dq200"',
    '"видео дсг dq 200"',
    '"устройство мехатроника dsg 7 dq200"',
)

def need(ok,msg):
    if not ok: raise RuntimeError(msg)

def now():
    return datetime.now(timezone.utc).isoformat()

def canon(s):
    return tuple(sorted(prev.tokens(s)))

def covered(s,term):
    whole=Counter(prev.tokens(s))
    small=Counter(prev.tokens(term))
    return all(whole[k]>=v for k,v in small.items())

def same_kind(a,b):
    """Preserve whether our unquoted negative is actually unquoted."""
    return canon(a)==canon(b) and (a.strip().startswith('"')==b.strip().startswith('"'))

def journal(j):
    j["updated_utc"]=now()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=160)
    print("DIRECT_EIGHT_NEGATIVES_20261218",
          json.dumps({k:j.get(k) for k in
            ("status","phrases_added","already_present","api_acknowledged","all_verified","error")},
            ensure_ascii=False)[:1100],flush=True)

def snapshot():
    # The old snapshot locks the pre-Dec-15 4000 RUB weekly budget.
    # Use the same live read fields without that stale fixed-budget test;
    # preserve the entire current campaign object in the before/after check.
    s=prev.read_lite()
    prev.verify_scope(s)
    strategy=s['campaign']['UnifiedCampaign']['BiddingStrategy']
    need(strategy['Search']['BiddingStrategyType']=='HIGHEST_POSITION' and
         strategy['Network']['BiddingStrategyType']=='SERVING_OFF' and
         strategy['Search']['HighestPosition']['WeeklySpendLimit']==2000000000,
         'Unexpected search strategy or current 2000 RUB budget')
    need(s["campaign"]["Id"]==CID and
         s["campaign"]["Name"]=="Leoparts | DQ200 | Товарная ЕПК | Поиск | Тест"
         and s["campaign"]["State"]=="ON" and
         len(s["groups"])==6 and len(s["ads"])==8 and len(s["keywords"])==272 and
         len(phrases(s["campaign"]))==700,
         "Unexpected campaign or inventory; fail closed")
    need(set(GROUPS).issubset({x["Id"] for x in s["groups"]}),"Target group missing")
    need(all(k["CampaignId"]==CID for k in s["keywords"]),"Cross campaign keyword")
    need(all(g["CampaignId"]==CID for g in s["groups"]),"Cross campaign group")
    return s

def plan(s):
    need(len(NEGATIVES)==8 and len(set(map(canon,NEGATIVES)))==8,
         "Expected eight distinct narrowly scoped phrases")
    for n in NEGATIVES:
        q=n.startswith('"')
        need((n.endswith('"') and n.count('"')==2) if q else '"' not in n,
             "Invalid quote structure "+n)
        need(2<=len(prev.tokens(n))<=7,"Overly broad or malformed exclusion "+n)
        need(n not in ('авито','ремонт','коробка','мехатроник','запчасти'),
             "Protected broad word")
    groups={g["Id"]:g for g in s["groups"]}
    manual={gid:[k["Keyword"] for k in s["keywords"]
                 if k["AdGroupId"]==gid and k["State"]=="ON"
                 and k["Keyword"]!="---autotargeting"] for gid in GROUPS}
    updates=[]
    already=[]
    for gid,name in GROUPS.items():
        g=groups[gid]
        need(g["Name"]==name and g["Status"]=="ACCEPTED","Group identity/status drift")
        old=phrases(g)
        need(len(set(old))==len(old),"Duplicate existing negative")
        add=[]
        for n in NEGATIVES:
            # Ensure no known currently active commercial phrase would be blocked.
            protected=prev.PROTECTED+manual[gid]
            collides=[x for x in protected if
                      (prev.exact_overlap(n,x) if n.startswith('"') else covered(x,n))]
            need(not collides,"Commercial keyword conflict with negative "+n+
                 ": "+str(collides[:3]))
            if any(same_kind(x,n) for x in old):
                already.append((gid,n))
            else:
                add.append(n)
        desired=old+add
        need(len(desired)<=250 and
             sum(len(re.sub(r'[\s+!"-]','',x)) for x in desired)<3900,
             "Negative phrase count/length limit for group "+str(gid))
        need(len({(canon(x),x.startswith('"')) for x in desired})==len(desired),
             "Canonical duplicate negatives in proposed group")
        if add:
            updates.append({"Id":gid,"NegativeKeywords":{"Items":desired}})
    return updates, already

def verify(b,a):
    original={g["Id"]:g for g in b["groups"]}
    refreshed={g["Id"]:g for g in a["groups"]}
    need(set(original)==set(refreshed),"Group ID inventory drift")
    checks={}
    for gid,g in original.items():
        x=prev.normalized_group(g)
        y=prev.normalized_group(refreshed[gid])
        old=x.pop("NegativeKeywords",{}).get("Items",[])
        new=y.pop("NegativeKeywords",{}).get("Items",[])
        expected=Counter((canon(n),n.startswith('"')) for n in old)
        if gid in GROUPS:
            for n in NEGATIVES: expected[(canon(n),n.startswith('"'))]=1
        actual=Counter((canon(n),n.startswith('"')) for n in new)
        good=(x==y and expected==actual)
        checks[str(gid)]={"verified":good,"before_count":len(old),
             "after_count":len(new),"other_fields_unchanged":x==y,
             "required_present":all(any(same_kind(v,n) for v in new)
                for n in NEGATIVES) if gid in GROUPS else True}
    others={"campaign":stable(b["campaign"])==stable(a["campaign"]),
            "ads":stable(b["ads"])==stable(a["ads"]),
            "keywords":stable(b["keywords"])==stable(a["keywords"])}
    return {"all_verified":all(v["verified"] for v in checks.values()) and
                all(others.values()),"other_collections_unchanged":others,
            "group_checks":checks}

def run():
    need(os.getenv("GITHUB_REF")=="refs/heads/main" and
         os.getenv("GITHUB_RUN_ATTEMPT")=="1","Main, first run only")
    need(not OUT.exists(),"Operation journal already exists: no replay")
    before=snapshot()
    updates,already=plan(before)
    count=sum(len(u["NegativeKeywords"]["Items"])-
       len(phrases(next(g for g in before["groups"] if g["Id"]==u["Id"])))
       for u in updates)
    need(count+len(already)==len(GROUPS)*len(NEGATIVES),"Unexpected scope")
    j={"operation":"LEOPARTS_DIRECT_20261218_8_IRRELEVANT_QUERIES",
       "approval_text":"почисть семантику после предложения 8 точных минус-фраз","campaign_id":CID,
       "negatives":NEGATIVES,"group_ids":sorted(GROUPS),
       "started_utc":now(),"status":"preflight","attempted_write":False,
       "api_acknowledged":False,"phrases_added":count,
       "already_present":len(already),
       "baseline_sha256":prev.digest(stable(before)),
       "planned_groups":[u["Id"] for u in updates],
       "group_counts_before":{str(g["Id"]):len(phrases(g)) for g in before["groups"]}}
    journal(j)
    fresh=snapshot()
    need(prev.digest(stable(fresh))==j["baseline_sha256"],
         "Concurrent change detected before write")
    if updates:
        need(set(u["Id"] for u in updates)<=set(GROUPS) and
             all(set(u)=={"Id","NegativeKeywords"} and
                 set(u["NegativeKeywords"])=={"Items"} for u in updates),
             "Unexpected API write fields")
        payload={"AdGroups":updates}
        j.update(status="write_intent",attempted_write=True)
        journal(j)
        writer.UPDATE,writer.SENT=payload,False
        try:
            response=writer.api("adgroups","update",payload)
            result=response.get("UpdateResults") or []
            j["api_acknowledged"]=(len(result)==len(updates) and
                {r.get("Id") for r in result}=={u["Id"] for u in updates}
                and all(not r.get("Errors") for r in result))
            j["api_warnings"]={str(r.get("Id")):r.get("Warnings")
               for r in result if r.get("Warnings")}
        except Exception as e:
            j["api_error_type"]=type(e).__name__
            j["api_error"]=str(e)[:240]
    else:
        j["api_acknowledged"]=True
    after=snapshot()
    check=verify(before,after)
    j.update(readback=check,all_verified=bool(check["all_verified"] and
        j["api_acknowledged"]),
        status=("applied_verified" if check["all_verified"] and j["api_acknowledged"]
            else "unverified_do_not_retry"),finished_utc=now())
    journal(j)
    need(j["all_verified"],"Not fully verified, do not retry automatically")

if __name__=="__main__":
    try:run()
    except Exception as e:
        if OUT.exists():
            try:
                j=json.loads(OUT.read_text(encoding="utf-8"))
                if j.get("status")!="applied_verified":
                    j.update(status="blocked_or_unverified",
                        error_type=type(e).__name__,error=str(e)[:320],
                        finished_utc=now())
                    journal(j)
            except Exception:
                pass
        print("DIRECT_EIGHT_ERROR",type(e).__name__,str(e)[:320],file=sys.stderr)
        sys.exit(1)
