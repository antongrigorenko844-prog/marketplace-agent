"""Apply only four owner-approved negatives to LEOPARTS Direct, with readback."""
from copy import deepcopy
from pathlib import Path
import json, os, sys, subprocess
from direct_mass_negatives_apply_20261120 import Client, campaign_read, phrases, stable, atomic_save, now, CID, GROUP_GET
import direct_two_groups_parts_negatives_20261122 as group_writer
import direct_preflight_20261120 as reader
from direct_semantic_filter_20261124 import overlap, cost, PROTECTED

GID = 5828476541
OUT = Path("data/direct_four_negatives_20261129_result.json")
CAMPAIGN = ['"магазин детали машин нижний тагил"', '"dq250 мехатроник"', '"мехатроника мпс 6 дст450 форд мондео4 бензин 2.0"']
GROUP = ['+какое масло лить +в мехатроник']
REQUIRED_OLD = ['"авито запчасти +для авто"', '"контрактные коробки дсг"', '"разборка запчастей б у"', '"мехатроник +на дсг 09g"', '"клонирование платы мехатроника dsg 7"']
REQUIRED_GROUP = '+какое масло заливать +в мехатроник'

def require(cond, message):
    if not cond: raise RuntimeError(message)

def save(j, durable=False):
    atomic_save(OUT, j)
    if durable: subprocess.run(["bash", ".github/scripts/save_data.sh", str(OUT)],check=True,timeout=180)

def snapshot(api):
    c=campaign_read(api)
    gr=api("adgroups","get",GROUP_GET).get("AdGroups")
    require(isinstance(gr,list) and len(gr)==6 and all(x.get("CampaignId")==CID for x in gr),"Groups inventory unexpected")
    k=reader.keywords()
    require(len(k)==272 and sum(x.get("Keyword")!="---autotargeting" for x in k)==266,"Keywords changed")
    require(c.get("Id")==CID and c.get("State")=="ON" and c.get("Name")==reader.NAME,"Campaign identity/state changed")
    s=c["UnifiedCampaign"]["BiddingStrategy"]
    require(s["Search"]["BiddingStrategyType"]=="HIGHEST_POSITION" and s["Network"]["BiddingStrategyType"]=="SERVING_OFF" and s["Search"]["HighestPosition"].get("WeeklySpendLimit")==4000000000,"Strategy or budget changed")
    require(any(x["Id"]==GID and x["Name"]=="DQ200 | Мехатроники общий запрос | Поиск" for x in gr),"General group changed")
    return {"campaign":c,"groups":sorted(gr,key=lambda x:x["Id"]),"keywords":sorted(k,key=lambda x:x["Id"])}

def group(s):return next(g for g in s["groups"] if g["Id"]==GID)
def lists(s):return {"campaign":phrases(s["campaign"]),"group":phrases(group(s))}
def protected(s):
    d=deepcopy(s)
    d["campaign"].pop("NegativeKeywords",None)
    group(d).pop("NegativeKeywords",None)
    return stable(d)
def matching(s,base,target):
    l=lists(s)
    return protected(s)==protected(base) and all(l[x]==target[x] for x in ("campaign","group"))

def update(api,scope,items):
    if scope=="campaign":
        req={"Campaigns":[{"Id":CID,"NegativeKeywords":{"Items":items}}]}
        api.allowed_update=req
        result=api("campaigns","update",req)
        ident=CID
    else:
        req={"AdGroups":[{"Id":GID,"NegativeKeywords":{"Items":items}}]}
        group_writer.UPDATE=req
        result=group_writer.api("adgroups","update",req)
        ident=GID
    rows=result.get("UpdateResults",[])
    require(len(rows)==1 and rows[0].get("Id")==ident and not rows[0].get("Errors"),"API update unconfirmed")
    return {"id":ident,"warnings":rows[0].get("Warnings",[])}

def run():
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main branch only")
    api=Client("apply")
    j={"operation":"direct-four-20261129","campaign":CID,"group":GID,"owner_authorized":True,"started":now(),"status":"preflight","attempted":False,"phases":{}}
    try:
        before=snapshot(api)
        old=lists(before)
        require(len(old["campaign"])>=694 and set(REQUIRED_OLD).issubset(old["campaign"]) and REQUIRED_GROUP in old["group"],"Approved historical negatives missing")
        manual=[k["Keyword"] for k in before["keywords"] if k["Keyword"]!="---autotargeting"]
        for scope,terms in (("campaign",CAMPAIGN),("group",GROUP)):
            eligible=manual if scope=="campaign" else [k["Keyword"] for k in before["keywords"] if k["AdGroupId"]==GID and k["Keyword"]!="---autotargeting"]
            for p in terms:
                require(not any(overlap(p,q) for q in eligible+PROTECTED),"Protected buyer phrase/keyword overlap: "+p)
        additions={"campaign":[p for p in CAMPAIGN if p not in old["campaign"]],"group":[p for p in GROUP if p not in old["group"]]}
        target={scope:old[scope]+additions[scope] for scope in ("campaign","group")}
        require(cost(target["campaign"])<=19000 and cost(target["group"])<=4000,"Negative size limit")
        j.update(before=before,terms={"campaign":CAMPAIGN,"group":GROUP},target=target,additions=additions,already_present={x:[t for t in (CAMPAIGN if x=="campaign" else GROUP) if t in old[x]] for x in ("campaign","group")})
        save(j,True)
        if not any(additions.values()):
            j["status"]="already_applied_verified"
        else:
            current=before
            for scope in ("campaign","group"):
                if not additions[scope]:continue
                live=lists(current)
                require(matching(snapshot(api),before,live),"Concurrent change before "+scope+" update")
                phase={"scope":scope,"before":live[scope],"target":target[scope],"attempted_at":now()}
                j["phases"][scope]=phase;j["attempted"]=True
                save(j,True)
                error=None
                try:phase["api"]=update(api,scope,target[scope])
                except Exception as exc:error=str(exc)[:250];phase["api_error"]=error
                observed=snapshot(api)
                expect=deepcopy(live);expect[scope]=target[scope]
                require(matching(observed,before,expect),"Readback mismatch after "+scope+"; do not retry")
                phase["verified"]=True;phase["verified_at"]=now()
                current=observed;save(j,True)
            require(matching(current,before,target),"Final readback differs")
            j["status"]="applied_verified"
        final=snapshot(api)
        require(matching(final,before,target),"Final independent readback mismatch")
        j["verification"]={"campaign_negative_count":len(lists(final)["campaign"]),"general_group_negative_count":len(lists(final)["group"]),"all_four_present":all(p in lists(final)["campaign"] for p in CAMPAIGN) and all(p in lists(final)["group"] for p in GROUP),"all_prior_preserved":set(old["campaign"])<=set(lists(final)["campaign"]) and set(old["group"])<=set(lists(final)["group"]),"other_settings_unchanged":protected(final)==protected(before)}
    except Exception as e:
        j["status"]="blocked_or_unverified";j["error"]=str(e)[:350]
    j["finished"]=now();save(j)
    print(json.dumps({x:j.get(x) for x in ("status","additions","verification","error")},ensure_ascii=False))
    return 0 if j["status"] in ("applied_verified","already_applied_verified") else 1

if __name__=="__main__":sys.exit(run())
