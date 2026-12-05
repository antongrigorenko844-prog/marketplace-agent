"""Owner-requested title-only update for the 34900 RUB DQ200 listing."""
import os,sys,json,re,time
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as p
KEY="leoparts-avito-dq200-no-exchange-34900-20261203-01"
ID=None
OLD="Мехатроник DQ200 DSG7 БЕЗ обмена Авито доставкой"
NEW="Мехатроник DSG 7 DQ200 без обмена Авито доставкой"
OUT=ROOT/"data/avito_dq200_title49_20261206_result.json"
BEFORE=ROOT/"data/avito_dq200_title49_20261206_before.xml"
AFTER=ROOT/"data/avito_dq200_title49_20261206.xml"
def check(ok,message):
    if not ok:raise ValueError(message)
def save(state,*paths):
    state["updated_at_utc"]=p.stamp();p.write_json(OUT,state);p.checkpoint([OUT,*paths],live=True)
    print("DQ200_TITLE49",json.dumps(state,ensure_ascii=False),flush=True)
def readback(state):
    try:
        item=b.listing_snapshot().get(ID)
        state["live_item"]=item
        state["live_title_verified"]=bool(item and item.get("title")==NEW and item.get("status")=="active" and int(item.get("price") or 0)==34900)
        if state["live_title_verified"]:state["status"]="live_title_verified"
    except Exception as ex:state["readback_error_type"]=type(ex).__name__
def main():
    global ID
    check(os.getenv("GITHUB_REF")=="refs/heads/main","Main only")
    p.current_main()
    mapping=b.autoload_read("/autoload/v2/items/avito_ids",params={"query":KEY})
    bound=[x for x in mapping.get("items",[]) if x.get("ad_id")==KEY]
    check(len(bound)==1 and str(bound[0].get("avito_id") or "").isdigit(),"Exact listing binding unavailable")
    ID=int(bound[0]["avito_id"])
    check(ID not in (8312205273,8477970233),"Protected older listing cannot be changed")
    live=b.listing_snapshot().get(ID)
    check(live and live.get("status")=="active" and int(live.get("price") or 0)==34900,"Target listing status or price differs")
    print("EXACT_TARGET",json.dumps(live,ensure_ascii=False),flush=True)
    state=json.loads(OUT.read_text()) if OUT.exists() else {"feed_id":KEY,"avito_id":ID,"requested_title":NEW,"title_only":True,"other_ads_modified":0,"price_changes":0,"photo_changes":0,"promotion_changes":0,"paid_services_purchased":0,"forced_imports":0}
    check(state.get("feed_id")==KEY and state.get("avito_id")==ID and state.get("requested_title")==NEW,"Scope differs")
    profile=b.profile();fingerprint=b.account_config_fingerprint(profile)
    release=gh("GET","/releases/tags/product-photos").json()
    asset=b.release_asset(release,"avito_tools_feed.xml");original=b.exact_asset_bytes(asset)
    _,ads=b.original_ads(original);check(KEY in ads,"Target missing from registered feed")
    blob=ads[KEY];ad=ET.fromstring(blob)
    check(ad.findtext("Price")=="34900" and len(ad.findall("Images/Image"))==7,"Protected price/gallery differs")
    if ad.findtext("Title")==NEW:
        state.update(status="title_already_in_registered_feed",public_feed_verified=True,published_asset_id=asset["id"])
        readback(state);save(state);return
    check(ad.findtext("Title")==OLD,"Unexpected existing title; do not overwrite")
    check(not state.get("publication_intent"),"Prior intent unresolved; no blind retry")
    check(len(NEW)==49,"Expected exactly 49 characters")
    matches=list(re.finditer(b"<Title(?:\\s[^>]*)?>.*?</Title>",blob,re.S))
    check(len(matches)==1,"Title tag not unique")
    m=matches[0];node=ET.Element("Title");node.text=NEW;tag=ET.tostring(node,encoding="utf-8")
    new_blob=blob[:m.start()]+tag+blob[m.end():]
    check(new_blob.replace(tag,b"<Title/>",1)==blob[:m.start()]+b"<Title/>"+blob[m.end():],"Non-title bytes changed")
    updated=original.replace(blob,new_blob,1)
    _,after=b.original_ads(updated)
    check(set(after)==set(ads) and all(after[k]==v for k,v in ads.items() if k!=KEY),"Other ads changed")
    check(after[KEY]==new_blob and ET.fromstring(new_blob).findtext("Title")==NEW,"Title patch differs")
    others={f["feed_url"]:b.sha(b.public_bytes(f["feed_url"])) for f in profile["feeds_data"] if f["feed_url"]!=b.URL}
    BEFORE.write_bytes(original);AFTER.write_bytes(updated)
    state.update(status="validated_title_only",previous_title=OLD,before_sha=b.sha(original),after_sha=b.sha(updated),old_asset_id=asset["id"])
    save(state,BEFORE,AFTER)
    stage="avito_tools_feed.dq200_title49_20261206_"+b.sha(updated)[:16]+".xml"
    backup="avito_tools_feed.before_dq200_title49_20261206_"+str(asset["id"])+".xml"
    b.upload_asset(release,stage,updated,"application/xml")
    current=gh("GET","/releases/tags/product-photos").json()
    staged=b.release_asset(current,stage);now=b.release_asset(current,"avito_tools_feed.xml")
    check(now["id"]==asset["id"] and b.exact_asset_bytes(now)==original,"Concurrent source update")
    check(not any(x.get("name")==backup for x in current["assets"]),"Backup collision")
    check(b.account_config_fingerprint(b.profile())==fingerprint and all(b.sha(b.public_bytes(url))==digest for url,digest in others.items()),"Profile or other feed changed")
    state.update(status="publication_intent",publication_intent=True,backup_name=backup,staged_asset_id=staged["id"]);save(state)
    p.current_main();rename_asset(asset["id"],backup)
    try:rename_asset(staged["id"],"avito_tools_feed.xml")
    except Exception:
        latest=gh("GET","/releases/tags/product-photos").json()
        if not any(x.get("name")=="avito_tools_feed.xml" for x in latest["assets"]):rename_asset(asset["id"],"avito_tools_feed.xml")
        raise
    final=b.release_asset(gh("GET","/releases/tags/product-photos").json(),"avito_tools_feed.xml")
    check(final["id"]==staged["id"] and b.exact_asset_bytes(final)==updated,"Published feed differs")
    check(b.account_config_fingerprint(b.profile())==fingerprint and all(b.sha(b.public_bytes(url))==digest for url,digest in others.items()),"Protected source changed")
    state.update(status="title_published_waiting_avito_import",public_feed_verified=True,published_asset_id=final["id"],only_title_changed=True,other_ads_byte_identical=True)
    readback(state);save(state,BEFORE,AFTER)
    for attempt in range(6):
        if state.get("live_title_verified"):break
        time.sleep(20)
        readback(state);save(state)
if __name__=="__main__":main()
