"""Owner-approved LEOPARTS DQ200 surgical semantic cleanup, 2026-12-03.

Only two group-negative updates for known paid irrelevant queries and three
keyword-text edits removing inline "-купить". Preserve campaign negatives,
other keywords, autotargeting settings, bids, goals, budget, ads and feed.
Run check then apply; journal an intent before each external write, never retry
an ambiguous write. Existing exact "контрактные запчасти кемерово" is preserved.
"""
from __future__ import annotations
import collections, copy, hashlib, json, os, re, subprocess, sys
import urllib.error, urllib.request
from datetime import datetime,timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from direct_mass_negatives_apply_20261120 import (
    Client, GROUP_GET, ADS_GET, campaign_read, phrases, stable, atomic_save
)
import direct_preflight_20261120 as reader
import direct_two_groups_parts_negatives_20261122 as group_writer
from direct_semantics_narrow_20261130 import snapshot

CID = 716316525
G_WITH = 5826183946
G_GENERAL = 5828476541
OUT = Path("data/direct_semantics_20261203/owner_cleanup.json")
TARGET_GROUPS = {
    G_WITH: (
        "DQ200 | Мехатроники с платой | Поиск",
        [
            '"автозапчасти для иномарок в красноярске контрактные запчасти"',
            '"евро авто запчасть бу для иномарок"',
        ],
    ),
    G_GENERAL: (
        "DQ200 | Мехатроники общий запрос | Поиск",
        ['"dq 200 коробка отзывы"'],
    ),
}
KEYS = {
    58544149377: (
        5826171512,
        "мехатроник dq200 без платы -купить -электронный -сбор",
        "мехатроник dq200 без платы -электронный -сбор",
    ),
    58545151245: (
        5826183946,
        "мехатроник dq200 с платой -электронный -купить -сбор",
        "мехатроник dq200 с платой -электронный -сбор",
    ),
    58545169890: (
        5826320196,
        "плата мехатроника dq200 -электронный -купить",
        "плата мехатроника dq200 -электронный",
    ),
}
PROTECTED = [
    "гидроаккумулятор мехатроник дсг7 усиленный",
    "гидроаккумулятор мехатроника dq200 купить",
    "купить мехатроник dq200",
    "мехатроник dq200 без платы купить",
    "мехатроник dq200 с платой купить",
    "плата мехатроника dq200 купить",
    "0am927769d купить", "0am927769e купить", "0am927769f купить",
    "0am927769g купить", "0am927769k купить",
    "ремкомплект мехатроника dq200",
    "гидроплита мехатроника dq200 купить",
]
BASE = "https://api.direct.yandex.com/json/v501/"
P = None

def stamp():
    return datetime.now(timezone.utc).isoformat()
def ensure(value, message):
    if not value:
        raise RuntimeError(message)
def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                   default=str,separators=(",",":")).encode()).hexdigest()
def tokens(t):
    return re.findall(r"[a-zа-яё0-9]+",str(t).lower().replace('"',"").replace("+","").replace("!",""))
def exact_overlap(negative, other):
    # Conservative simulation of quoted negative: same token count and words.
    a,b=tokens(negative),tokens(other)
    return len(a)==len(b) and collections.Counter(a)==collections.Counter(b)
def normalized_group(g):
    x=stable(copy.deepcopy(g))
    x["NegativeKeywords"]={"Items":sorted((g.get("NegativeKeywords") or {}).get("Items") or [])}
    return x
def protected(s, excluding_group_ids=()):
    c=stable(copy.deepcopy(s["campaign"]))
    groups={g["Id"]:normalized_group(g) for g in s["groups"]}
    for gid in excluding_group_ids:
        groups[gid].pop("NegativeKeywords",None)
    return {"campaign":c,
            "groups":groups,
            "ads":stable(s["ads"])}
def keyword_signature(k):
    return {p:k.get(p) for p in ("Id","CampaignId","AdGroupId","Keyword","State")}
def snapshot_for_journal(s):
    return {
        "campaign_state":s["campaign"].get("State"),
        "campaign_neg_count":len(phrases(s["campaign"])),
        "groups":{str(g["Id"]):sorted((g.get("NegativeKeywords") or {}).get("Items") or [])
                  for g in s["groups"]},
        "keywords":{str(k["Id"]):keyword_signature(k) for k in s["keywords"]},
        "protected_sha256":digest(protected(s, TARGET_GROUPS)),
        "ads_count":len(s["ads"]),
    }
def save(j):
    j["updated_utc"]=stamp()
    atomic_save(OUT,j)
    subprocess.run(["bash",".github/scripts/save_data.sh",str(OUT)],check=True,timeout=165)
    print("DQ200_OWNER_CLEANUP",j.get("status"),flush=True)
def verify_scope(s):
    ensure(len(s["groups"])==6 and len(s["ads"])==8 and
           len(s["keywords"])==272,"Unexpected campaign inventory")
    ensure(len(phrases(s["campaign"]))==700,"Campaign negative set drift")
    ensure(s["campaign"]["State"]=="ON","Campaign no longer active")
    ensure(sum(k.get("Keyword")=="---autotargeting" for k in s["keywords"])==6,
           "Autotargeting inventory drift")
    ensure(all(k.get("CampaignId")==CID for k in s["keywords"]),
           "Cross-campaign keyword")
    ensure(not any("гидроаккумулятор" in n
                   for n in phrases(s["campaign"])),
           "Protected hydroaccumulator negative unexpectedly added")
def plan(s):
    verify_scope(s)
    ids={g["Id"]:g for g in s["groups"]}
    keys={k["Id"]:k for k in s["keywords"]}
    changed=[]
    for gid,(name,terms) in TARGET_GROUPS.items():
        ensure(ids[gid]["Name"]==name,"Target group identity changed")
        old=(ids[gid].get("NegativeKeywords") or {}).get("Items") or []
        ensure(len(set(old))==len(old),"Duplicate group negatives")
        for term in terms:
            ensure(term.startswith('"') and term.endswith('"') and 1<=len(tokens(term))<=7,
                   "Bad phrase syntax or too many words")
            ensure(term not in old,"Negative already present: "+term)
            avoid=PROTECTED+[k["Keyword"] for k in s["keywords"]
                             if k["AdGroupId"]==gid and k["Keyword"]!="---autotargeting"]
            collisions=[word for word in avoid if exact_overlap(term,word)]
            ensure(not collisions,"Potential buyer-keyword collision: "+str(collisions[:4]))
        proposed=old+terms
        ensure(len(set(proposed))==len(proposed),"Repeated target negatives")
        ensure(sum(len(re.sub(r'[\s\+\!\-"]','',x)) for x in proposed)<3900,
               "Too many negative characters for group")
        changed.append({"Id":gid,"NegativeKeywords":{"Items":proposed}})
    keyword_plan=[]
    for ident,(gid,old,new) in KEYS.items():
        k=keys.get(ident)
        ensure(k and k["AdGroupId"]==gid and k["Keyword"]==old
               and k["State"]=="ON","Protected keyword baseline changed: "+str(ident))
        ensure("-купить" not in new and old.replace(" -купить","")==new,
               "Exact one inline negative must be removed: "+str(ident))
        ensure(not any(x["AdGroupId"]==gid and x["Id"]!=ident
                       and x["Keyword"]==new for x in s["keywords"]),
               "Would duplicate existing exact keyword")
        keyword_plan.append({"Id":ident,"Keyword":new})
    ensure(len(changed)==2 and len(keyword_plan)==3,"Scope different from approved")
    ensure(all(not any(n in [e["NegativeKeywords"]["Items"] for e in changed]
                       for n in []) for _ in [0]),"Validation")
    return {"groups":changed,"keywords":keyword_plan}

def read_scope():
    cli=Client("check")
    s=snapshot(cli)
    verify_scope(s)
    return s

def read_lite():
    cli=Client("check")
    camp=campaign_read(cli)
    groups=cli("adgroups","get",GROUP_GET).get("AdGroups")
    ads=cli("ads","get",ADS_GET).get("Ads")
    keys=reader.keywords()
    ensure(isinstance(groups,list) and len(groups)==6 and
           isinstance(ads,list) and len(ads)==8,"Live campaign objects unavailable")
    return {"campaign":camp,"groups":sorted(groups,key=lambda x:x["Id"]),
            "ads":sorted(ads,key=lambda x:x["Id"]),
            "keywords":sorted(keys,key=lambda x:x["Id"])}

def writer_keywords(params):
    ensure(len(params.get("Keywords") or [])==3 and
           {e["Id"] for e in params["Keywords"]}==set(KEYS),
           "Unapproved keyword write")
    for e in params["Keywords"]:
        ensure(e["Keyword"]==KEYS[e["Id"]][2],"Unapproved keyword replacement")
    token=os.environ.get("YANDEX_DIRECT_TOKEN")
    ensure(token,"No Yandex Direct token")
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json; charset=utf-8",
             "Accept-Language":"en"}
    if os.environ.get("YANDEX_DIRECT_LOGIN"):
        headers["Client-Login"]=os.environ["YANDEX_DIRECT_LOGIN"]
    req=urllib.request.Request(BASE+"keywords",method="POST",headers=headers,
          data=json.dumps({"method":"update","params":params},ensure_ascii=False).encode())
    try:
        with urllib.request.urlopen(req,timeout=65) as response:
            data=response.read(1024*1024+1)
    except urllib.error.HTTPError as error:
        status=error.code;error.close()
        raise RuntimeError("keywords.update HTTP "+str(status)) from None
    except Exception:
        raise RuntimeError("Keyword write uncertain: transport failure") from None
    ensure(len(data)<=1024*1024,"Keyword result too large")
    response=json.loads(data)
    if response.get("error"):
        raise RuntimeError("Keyword update API error code "+
                           str(response["error"].get("error_code")))
    rows=(response.get("result") or {}).get("UpdateResults")
    ensure(isinstance(rows,list) and len(rows)==3,"Partial keyword result")
    ensure(not any(x.get("Errors") for x in rows),"Keyword update item errors")
    return [{"Id":x.get("Id"),
             "warning_codes":[w.get("Code") for w in x.get("Warnings",[])]}
            for x in rows]

def verify_groups(after,before,changed):
    b={g["Id"]:g for g in before["groups"]}
    a={g["Id"]:g for g in after["groups"]}
    ensure(set(a)==set(b),"Ad group IDs changed")
    wanted={x["Id"]:sorted(x["NegativeKeywords"]["Items"]) for x in changed}
    checks={}
    for gid in b:
        old=normalized_group(b[gid])
        now=normalized_group(a[gid])
        if gid in wanted:
            old["NegativeKeywords"]={"Items":wanted[gid]}
        checks[str(gid)]=(old==now)
    return {"all_expected":all(checks.values()),"by_group":checks,
            "campaign_preserved":stable(before["campaign"])==stable(after["campaign"]),
            "ads_preserved":stable(before["ads"])==stable(after["ads"]),
            "keywords_preserved":[keyword_signature(k) for k in before["keywords"]]==
                                  [keyword_signature(k) for k in after["keywords"]]}

def verify_keywords(before,after,update_result):
    baseline={k["Id"]:k for k in before["keywords"]}
    fresh={k["Id"]:k for k in after["keywords"]}
    others={id for id in baseline if id not in KEYS}
    unchanged=all(id in fresh and
                  keyword_signature(baseline[id])==keyword_signature(fresh[id])
                  for id in others)
    all_groups=all(normalized_group(a)==normalized_group(b)
                   for a,b in zip(after["groups"],before["groups"]))
    campaign_ok=stable(before["campaign"])==stable(after["campaign"])
    ads_ok=stable(before["ads"])==stable(after["ads"])
    status={}
    for id,(gid,old,desired) in KEYS.items():
        matches=[k for k in after["keywords"]
                 if k.get("Keyword")==desired and k.get("AdGroupId")==gid
                 and k.get("State")=="ON"]
        resultid=update_result.get(id,{}).get("Id")
        if resultid is not None:
            matches=[k for k in matches if k["Id"]==resultid]
        status[str(id)]={"target":desired,"matched_active_ids":[k["Id"] for k in matches],
                         "result_id":resultid,"correct":len(matches)==1}
    return {"untouched_keywords_unchanged":unchanged,"ads_unchanged":ads_ok,
            "campaign_unchanged":campaign_ok,"adgroups_unchanged":all_groups,
            "new_phrases":status,
            "all_verified":unchanged and ads_ok and campaign_ok and all_groups
                           and all(x["correct"] for x in status.values())}

def check():
    ensure(os.environ.get("GITHUB_REF")=="refs/heads/main","Only main")
    ensure(not OUT.exists(),"Prior operation receipt exists; no duplicate attempt")
    s=read_scope()
    p=plan(s)
    j={"operation":"LEOPARTS_DIRECT_20261203_SURGICAL","mode":"check",
       "approved_by_owner":True,"campaign":CID,"started_utc":stamp(),
       "status":"preflight_ready","mutations_verified":0,
       "baseline":snapshot_for_journal(s),
       "planned_group_updates":p["groups"],"planned_keyword_updates":p["keywords"],
       "reused_existing_negative":'"контрактные запчасти кемерово"',
       "notes":"No broad exclusions, no landing changes, no new keywords."}
    save(j)
    return 0

def apply():
    ensure(os.environ.get("GITHUB_REF")=="refs/heads/main","Only main")
    ensure(OUT.exists(),"Missing preflight receipt")
    j=json.loads(OUT.read_text())
    ensure(j["status"]=="preflight_ready" and
           j["operation"]=="LEOPARTS_DIRECT_20261203_SURGICAL",
           "Prior attempt or changed preflight: never blindly retry")
    b=read_scope()
    ensure(snapshot_for_journal(b)==j["baseline"],"Baseline changed after check")
    p=plan(b)
    ensure(p["groups"]==j["planned_group_updates"] and
           p["keywords"]==j["planned_keyword_updates"],"Expected changes drift")
    j.update(mode="apply",status="groups_write_intent",started_apply_utc=stamp())
    save(j)
    # Stage 1. Single batch, narrow ad-group negatives only.
    req={"AdGroups":p["groups"]}
    group_writer.UPDATE=req
    group_writer.SENT=False
    try:
        response=group_writer.api("adgroups","update",req)
        rr=response.get("UpdateResults")
        j["groups_acknowledged"]=isinstance(rr,list) and len(rr)==2 and \
            {x.get("Id") for x in rr}==set(TARGET_GROUPS) and \
            not any(x.get("Errors") for x in rr)
        j["group_warnings"]=[
            {"id":x.get("Id"),"codes":[w.get("Code") for w in x.get("Warnings",[])]}
            for x in rr or []]
    except Exception as ex:
        j["group_write_error_type"]=type(ex).__name__
        j["groups_acknowledged"]=False
    observed=read_lite()
    vr=verify_groups(observed,b,p["groups"])
    j["group_readback"]=vr
    if not vr["all_expected"] or not vr["campaign_preserved"] or not vr["ads_preserved"] or \
       not vr["keywords_preserved"]:
        j["status"]="group_unverified_do_not_retry"
        j["finished_utc"]=stamp()
        save(j)
        return 1
    j["status"]="groups_applied_verified"
    j["mutations_verified"]=2
    save(j)

    # Stage 2. Remove -купить ONLY from three existing keyword phrases.
    # Yandex may mint new keyword IDs; preserve returned IDs and old historical stats.
    latest=read_lite()
    ensure(verify_groups(latest,b,p["groups"])["all_expected"],
           "Groups changed after verified update: no keyword write")
    ensure([keyword_signature(k) for k in observed["keywords"]]==
           [keyword_signature(k) for k in latest["keywords"]],
           "Keywords changed concurrently")
    j["status"]="keywords_write_intent"
    save(j)
    result=None
    try:
        result=writer_keywords({"Keywords":p["keywords"]})
        j["keyword_api_results"]=result
    except Exception as ex:
        j["keyword_write_error_type"]=type(ex).__name__
    read_after=read_lite()
    mapping={origin:res for origin,res in zip(KEYS,result or [])}
    v=verify_keywords(latest,read_after,mapping)
    j["keyword_readback"]=v
    j["status"]="applied_verified" if v["all_verified"] else \
                "keywords_unverified_do_not_retry"
    j["mutations_verified"]=5 if v["all_verified"] else 2
    j["finished_utc"]=stamp()
    save(j)
    return 0 if v["all_verified"] else 1

if __name__=="__main__":
    mode=sys.argv[1] if len(sys.argv)==2 else None
    ensure(mode in ("check","apply"),"Choose check/apply")
    sys.exit(check() if mode=="check" else apply())
