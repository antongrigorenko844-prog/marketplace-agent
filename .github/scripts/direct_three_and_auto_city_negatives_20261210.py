"""Owner-requested narrowly scoped Yandex Direct negatives, December 10, 2026.
Three observed precise junk queries + conservative shared 'авторазбор +в' city pattern
in four currently active product groups. Only AdGroups.NegativeKeywords can change.
No bid, goals, ads, keywords, campaign, or paused-group mutations.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json, os, sys, subprocess, re

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0,str(ROOT/".github/scripts"))
import direct_owner_semantics_cleanup_20261203 as prev
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save, phrases, stable

CID=716316525
OUT=ROOT/"data/direct_three_and_auto_city_negatives_20261210_result.json"
SOURCE=ROOT/"data/direct_semantics_20261202_live.json"
GROUP_NAMES={
  5826171512:"DQ200 | Мехатроники без платы | Поиск",
  5826183946:"DQ200 | Мехатроники с платой | Поиск",
  5826320196:"Название: DQ200 | Электронные платы | Поиск.",
  5828476541:"DQ200 | Мехатроники общий запрос | Поиск",
}
EXACT=(
  (5826171512,"авторазбор в якутске",'"авторазбор в якутске"',78.16,"2026-12-10"),
  (5826171512,"автозапчасти для легковых автомобилей",'"автозапчасти для легковых автомобилей"',48.58,"2026-12-09"),
  (5826320196,"плата мехатроника dsg 7 dq500",'"плата мехатроника dsg 7 dq500"',26.32,"2026-12-09"),
)
AUTO_CITY="авторазбор +в"
COVERED_GROUPS=set(GROUP_NAMES)
EXPECTED_NEW=3+len(COVERED_GROUPS)

def require(ok,msg):
  if not ok: raise RuntimeError(msg)

def now():
  return datetime.now(timezone.utc).isoformat()

def canon(term):
  return tuple(sorted(prev.tokens(term)))

def tokens_cover(subset,whole):
  a,b=Counter(prev.tokens(subset)),Counter(prev.tokens(whole))
  return all(b[k]>=n for k,n in a.items())

def record(j):
  j["updated_utc"]=now()
  atomic_save(OUT,j)
  subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=165)
  print("DQ200_DIRECT_NEGATIVE_OPERATION",json.dumps({k:j.get(k) for k in
    ["status","phrases_added","api_acknowledged","all_verified","error"]},ensure_ascii=False),flush=True)

def read_audit():
  d=json.loads(SOURCE.read_text(encoding="utf-8"))
  require(d.get("campaign_id")==CID and d.get("mode")=="read_only" and
    d.get("status")=="complete" and d.get("errors")=={},
    "Complete read-only Yandex Direct source is required")
  require(d.get("dates_msk",{}).get("to")=="2026-12-10" and
    str(d.get("checked_utc","")).startswith("2026-12-10"),
    "Paid query audit must have been captured on December 10")
  q=d["sections"]["search_queries"]["result"]
  require(q.get("coverage_complete") and not q.get("errors"),"Paid query coverage incomplete")
  out=[]
  for gid,query,negative,cost,day in EXACT:
    rows=[x for x in q["most_expensive_queries"] if x.get("query")==query
      and str(x.get("group_id"))==str(gid)]
    require(len(rows)==1,"Missing exactly one paid query "+query)
    r=rows[0]
    require(abs(float(r["cost_rub"])-cost)<.011 and r["clicks"]>0 and
      float(r["conversions_reported"])==0 and day in r.get("dates",[]),
      "Paid query evidence mismatch "+query)
    require(negative.startswith('"') and negative.endswith('"') and
      3<=len(prev.tokens(negative))<=7 and canon(negative)==canon(query),
      "Unsafe exact negative "+negative)
    out.append({"group_id":gid,"query":query,"negative":negative,
      "cost_rub":cost,"date":day})
  require(round(sum(r["cost_rub"] for r in out),2)==153.06,"Exact evidence spend mismatch")
  require(AUTO_CITY=="авторазбор +в" and len(prev.tokens(AUTO_CITY))==2,
    "Expected the conservative 2-term city filter")
  return out,d["checked_utc"]

def snapshot():
  s=prev.read_scope()
  require(s["campaign"]["Id"]==CID and s["campaign"]["State"]=="ON" and
    len(s["groups"])==6 and len(s["ads"])==8 and len(s["keywords"])==272 and
    len(phrases(s["campaign"]))==700,"Campaign inventory changed")
  return s

def negatives_by_group():
  out=defaultdict(list)
  for gid,query,negative,cost,day in EXACT:
    out[gid].append(negative)
  for gid in COVERED_GROUPS:
    out[gid].append(AUTO_CITY)
  require(sum(map(len,out.values()))==EXPECTED_NEW,"Expected seven group additions")
  return dict(out)

def propose(b,req):
  groups={g["Id"]:g for g in b["groups"]}
  require(set(GROUP_NAMES).issubset(groups),"Required group disappeared")
  paused=[g for g in b["groups"] if g["Id"] not in GROUP_NAMES]
  require(len(paused)==2,"Two paused component groups expected")
  manual=defaultdict(list)
  for k in b["keywords"]:
    if k["State"]=="ON" and k["Keyword"]!="---autotargeting":
      manual[k["AdGroupId"]].append(k["Keyword"])
  updates=[]
  already=[]
  for gid,name in GROUP_NAMES.items():
    grp=groups[gid]
    require(grp["CampaignId"]==CID and grp["Name"]==name and grp["Status"]=="ACCEPTED",
      "Group identity or status changed "+str(gid))
    previous=phrases(grp)
    require(len(previous)==len(set(previous)),"Preexisting duplicates "+str(gid))
    old_canon={canon(n) for n in previous}
    additions=[]
    for neg in req[gid]:
      is_city=(neg==AUTO_CITY)
      require((is_city and not neg.startswith('"')) or
        (neg.startswith('"') and neg.endswith('"') and neg!=AUTO_CITY),
        "Expected exact quoted or conservative city pattern")
      require(2<=len(prev.tokens(neg))<=7,"Overly broad negative")
      protected=prev.PROTECTED+manual[gid]
      collisions=[k for k in protected if
        (tokens_cover(neg,k) if is_city else canon(neg)==canon(k))]
      require(not collisions,"Buyer keyword collision on "+neg+": "+str(collisions[:3]))
      if canon(neg) in old_canon:
        already.append({"group":gid,"negative":neg})
      else:
        additions.append(neg)
    require(len(set(map(canon,additions)))==len(additions),"Duplicate planned negative")
    next_list=previous+additions
    require(len(next_list)<=250 and
      sum(len(re.sub(r'[\s+!"-]','',x)) for x in next_list)<3900,
      "Group negative text limit "+str(gid))
    if additions:
      updates.append({"Id":gid,"NegativeKeywords":{"Items":next_list}})
  return updates,already

def verify(before,after,req):
  old={g["Id"]:g for g in before["groups"]}
  new={g["Id"]:g for g in after["groups"]}
  require(set(old)==set(new),"Group IDs changed")
  details={}
  for gid in old:
    b=prev.normalized_group(old[gid])
    a=prev.normalized_group(new[gid])
    bn=b.pop("NegativeKeywords",{}).get("Items",[])
    an=a.pop("NegativeKeywords",{}).get("Items",[])
    # Preserve every other group field, including name, regions and status.
    unchanged=(b==a)
    expected=Counter(canon(z) for z in bn)
    for neg in req.get(gid,[]):
      expected[canon(neg)]=max(expected[canon(neg)],1)
    actual=Counter(canon(z) for z in an)
    extra_has_preposition=True
    if gid in COVERED_GROUPS:
      x=[v for v in an if canon(v)==canon(AUTO_CITY)]
      extra_has_preposition=len(x)==1 and any(
        "+в" in v.split() or "!в" in v.split() for v in x
      ) and all('"' not in v for v in x)
    details[str(gid)]={"name":old[gid]["Name"],
      "other_fields_unchanged":unchanged,
      "exact_expected_set":expected==actual,
      "all_required_present":all(actual[canon(v)] for v in req.get(gid,[])),
      "city_stopword_operator_preserved":extra_has_preposition,
      "old_count":len(bn),"new_count":len(an),
      "additions":[v for v in an if canon(v) not in {canon(z) for z in bn}]}
  campaign_ok=stable(before["campaign"])==stable(after["campaign"])
  ads_ok=stable(before["ads"])==stable(after["ads"])
  keys_ok=stable(before["keywords"])==stable(after["keywords"])
  valid=all(d["other_fields_unchanged"] and d["exact_expected_set"] and
    d["all_required_present"] and d["city_stopword_operator_preserved"]
    for d in details.values())
  return {"all_verified":valid and campaign_ok and ads_ok and keys_ok,
    "campaign_unchanged":campaign_ok,"ads_unchanged":ads_ok,
    "keywords_unchanged":keys_ok,"groups":details}

def run():
  require(os.environ.get("GITHUB_REF")=="refs/heads/main","Must run on main")
  require(not OUT.exists(),"Prior attempt exists: never replay writes")
  evidence,stamp=read_audit()
  req=negatives_by_group()
  b=snapshot()
  updates,already=propose(b,req)
  planned=sum(len(x["NegativeKeywords"]["Items"])-
    len(phrases(next(g for g in b["groups"] if g["Id"]==x["Id"])))
    for x in updates)
  require(planned+len(already)==EXPECTED_NEW,"Unexpected addition count")
  j={"operation":"LEOPARTS_DIRECT_THREE_EXACT_AND_CITY_NEG_20261210",
     "owner_approval":"исключай и у меня вопрос почему бы не поставить исключения авторазбора на все города?",
     "campaign_id":CID,"audit_at":stamp,"started_utc":now(),
     "status":"preflight_ready","attempted_write":False,
     "api_acknowledged":False,"historical_three_spend_rub":153.06,
     "exact_paid_query_evidence":evidence,
     "conservative_city_filter":AUTO_CITY,"city_filter_group_ids":sorted(COVERED_GROUPS),
     "baseline":b,"planned_changes":updates,"already_present":already,
     "phrases_added":planned}
  record(j)
  c=snapshot()
  require(prev.digest(stable(c))==prev.digest(stable(b)),
    "Settings changed after preflight: do not overwrite")
  if updates:
    require({x["Id"] for x in updates}<=COVERED_GROUPS and
      all(set(x)=={"Id","NegativeKeywords"} and
        set(x["NegativeKeywords"])=={"Items"} for x in updates),
      "Unexpected write fields")
    j.update(status="write_intent",attempted_write=True)
    record(j)
    writer.UPDATE,writer.SENT={"AdGroups":updates},False
    try:
      response=writer.api("adgroups","update",{"AdGroups":updates})
      rows=response.get("UpdateResults")
      j["api_result"]=response
      j["api_acknowledged"]=isinstance(rows,list) and len(rows)==len(updates) and \
        {x.get("Id") for x in rows}=={x["Id"] for x in updates} and \
        all(not x.get("Errors") for x in rows)
    except Exception as e:
      j["write_error_type"]=type(e).__name__
      j["write_error"]=str(e)[:300]
  else: j["api_acknowledged"]=True
  a=snapshot()
  v=verify(b,a,req)
  j.update(readback=v,all_verified=v["all_verified"] and j["api_acknowledged"],
    status="applied_verified" if v["all_verified"] and j["api_acknowledged"]
           else "readback_unverified_no_retry",finished_utc=now())
  record(j)
  require(j["all_verified"],"Direct change was not fully verified; do not retry")

if __name__=="__main__":
  try:run()
  except Exception as e:
    if OUT.exists():
      j=json.loads(OUT.read_text(encoding="utf-8"))
      if j.get("status")!="applied_verified":
        j.update(status="blocked_or_unverified",error_type=type(e).__name__,
          error=str(e)[:320],finished_utc=now())
        try:record(j)
        except Exception:atomic_save(OUT,j)
    print("DIRECT_NEGATIVES_20261210_ERROR",type(e).__name__,str(e)[:320],file=sys.stderr)
    sys.exit(1)
