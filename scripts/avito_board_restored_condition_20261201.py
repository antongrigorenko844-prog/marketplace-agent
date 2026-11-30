"""Fix inaccurate "new boards" claim ONLY in Avito item 8580863654.

User explicitly confirms all D/E/F/G/K boards are ORIGINAL, factory-restored,
and road-tested; change single sentence in Description and Condition to Б/у.
Preserve title, price, gallery, shipping, all 173 regional manual bids,
search boost x2, XL service (separately active), all other feed XML bytes.
No forced import, no other listing updates and no paid promotion change.
"""
from __future__ import annotations
import copy
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from datetime import datetime,timezone
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as base
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as pipeline

FEED_ID="leoparts-avito-electronic-boards-20261127-01"
AVITO_ID=8580863654
FEED_ASSET="avito_tools_feed.xml"
DRAFT=ROOT/"drafts/avito_electronic_boards_20261127.json"
OUT=ROOT/"data/avito_boards_factory_restored_20261201_result.json"
BEFORE=ROOT/"data/avito_boards_factory_restored_20261201_before.xml"
AFTER=ROOT/"data/avito_boards_factory_restored_20261201.xml"
SENTENCE_OLD="Все перечисленные платы новые."
SENTENCE_NEW="Все перечисленные платы — ОРИГИНАЛЬНЫЕ, восстановленные в заводских условиях и протестированные на автомобиле."
EXPECTED_TITLE="Электронная плата мехатроника DQ200 DSG7 0AM927769D/E/F/G/K"
J={}

def require(ok,msg):
    if not ok:raise ValueError(msg)
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def save(*files):
    J["updated_utc"]=now()
    pipeline.write_json(OUT,J)
    pipeline.checkpoint([OUT,*files],live=True)
    print("AVITO_RESTORED_BOARDS",J["status"],flush=True)
def require_binding():
    data=base.autoload_read("/autoload/v2/items/avito_ids",params={"query":FEED_ID})
    matches=[x for x in data.get("items",[]) if str(x.get("ad_id"))==FEED_ID]
    require(len(matches)==1 and str(matches[0].get("avito_id"))==str(AVITO_ID),
            "Feed ID not bound to exact Avito listing")
def protect(ad):
    return {
        "id":ad.findtext("Id"),
        "title":ad.findtext("Title"),
        "price":ad.findtext("Price"),
        "category":ad.findtext("Category"),
        "goods_type":ad.findtext("GoodsType"),
        "seller_ad_status":ad.findtext("AdStatus"),
        "fee":ad.findtext("ListingFee"),
        "photo_urls":[x.get("url") for x in ad.findall("Images/Image")],
        "manual_promo":ad.findtext("Promo"),
        "manual_region_count":len(ad.findall("PromoManualOptions/Item")),
        "search_multiplier":ad.findtext("PromoBidcorrectionsPlacement"),
        "all_other_tags":[(x.tag,ET.tostring(x,encoding="unicode")) for x in ad
                          if x.tag not in ("Description","Condition")],
    }
def draft():
    d=json.loads(DRAFT.read_text(encoding="utf-8"))
    require(d.get("draft_id")==FEED_ID and d.get("condition")=="Новое" and
            d.get("title")==EXPECTED_TITLE and d.get("price_rub")==36500 and
            d.get("description","").count(SENTENCE_OLD)==1 and
            [x.get("sku") for x in d.get("boards",[])]==["0AM927769"+v for v in "DEFGK"],
            "Existing product draft identity/description/state differs")
    return d
def make_updated_xml(old):
    _,ads=base.original_ads(old)
    require(FEED_ID in ads,"Target Avito listing missing from current feed")
    blob=ads[FEED_ID]
    element=ET.fromstring(blob)
    before_protect=protect(element)
    desc=element.findtext("Description")
    require(element.findtext("Id")==FEED_ID and
            element.findtext("Title")==EXPECTED_TITLE and
            element.findtext("Price")=="36500" and
            element.findtext("Condition")=="Новое" and
            desc.count(SENTENCE_OLD)==1,"Current target claim/state/price changed")
    require(before_protect["fee"]=="Package" and
            before_protect["seller_ad_status"]=="Free" and
            before_protect["manual_promo"]=="Manual" and
            before_protect["manual_region_count"]==173 and
            before_protect["search_multiplier"]=="2" and
            len(before_protect["photo_urls"])==18,
            "Existing listing gallery/promotions differ; do not touch")

    replacements=[]
    for name,new_content in (
        ("Description",desc.replace(SENTENCE_OLD,SENTENCE_NEW)),
        ("Condition","Б/у"),
    ):
        rx=rb"<"+name.encode()+rb"(?:\s[^>]*)?>.*?</"+name.encode()+rb">"
        found=list(re.finditer(rx,blob,re.S))
        require(len(found)==1,"Expected unique "+name+" element")
        repl=ET.Element(name);repl.text=new_content
        replacements.append((name,found[0].group(),ET.tostring(repl,encoding="utf-8")))
    new_blob=blob
    for name,bef,aft in replacements:
        require(new_blob.count(bef)==1,"Ambiguous old "+name+" content")
        new_blob=new_blob.replace(bef,aft,1)
    verify_old=blob
    verify_new=new_blob
    for name,bef,aft in replacements:
        verify_old=verify_old.replace(bef,b"<CHANGED/>",1)
        verify_new=verify_new.replace(aft,b"<CHANGED/>",1)
    require(verify_new==verify_old,"Another XML field accidentally changed")
    new=old.replace(blob,new_blob,1)
    _,new_ads=base.original_ads(new)
    require(len(new_ads)==len(ads) and set(new_ads)==set(ads) and
            all(new_ads[key]==value for key,value in ads.items() if key!=FEED_ID),
            "Unrelated Avito listings changed")
    fresh=ET.fromstring(new_ads[FEED_ID])
    require(protect(fresh)==before_protect and
            fresh.findtext("Condition")=="Б/у" and
            fresh.findtext("Description")==desc.replace(SENTENCE_OLD,SENTENCE_NEW),
            "Protected data changed or intended change not present")
    return new, before_protect,desc.replace(SENTENCE_OLD,SENTENCE_NEW)

def main():
    global J
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main branch only")
    pipeline.current_main()
    J=(json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {
      "status":"started","avito_id":AVITO_ID,"feed_id":FEED_ID,
      "user_request":"original restored boards, factory conditions, vehicle tested",
      "owner_authorized":True,"other_listings_changed":False,
      "promotions_changed":False,"price_changed":False,"gallery_changed":False,
      "forced_imports":0,"seller_account_writes":0,"started_utc":now()})
    require(J.get("avito_id")==AVITO_ID and J.get("feed_id")==FEED_ID,
            "Journal belongs to another Avito item")
    try:
        d=draft()
        require_binding()
        profile=base.profile()
        require(sum(x.get("feed_url")==base.URL for x in profile["feeds_data"])==1,
                "Registered tools feed missing or repeated")
        profile_fp=base.account_config_fingerprint(profile)
        release=gh("GET","/releases/tags/product-photos").json()
        old_asset=base.release_asset(release,FEED_ASSET)
        old=base.exact_asset_bytes(old_asset)
        new,protected,new_description=make_updated_xml(old)
        other_feeds={f["feed_url"]:sha(base.public_bytes(f["feed_url"]))
          for f in profile["feeds_data"] if f["feed_url"]!=base.URL}
        BEFORE.write_bytes(old);AFTER.write_bytes(new)
        J.update(status="validated_only_description_and_condition",
            previous_sentence=SENTENCE_OLD,
            replacement_sentence=SENTENCE_NEW,
            condition_before="Новое",condition_after="Б/у",
            before_asset_id=old_asset["id"],before_sha256=sha(old),
            after_sha256=sha(new),preserved_fields=protected,
            external_feed_fingerprints=other_feeds,
            seller_profile_fingerprint=profile_fp,
            all_other_ads_bytes_unchanged=True,
            only_condition_and_description_changed=True)
        save(BEFORE,AFTER)

        staged_name="avito_tools_feed.board_restored_20261201_"+sha(new)[:16]+".xml"
        backup_name="avito_tools_feed.before_board_restored_20261201_"+str(old_asset["id"])+".xml"
        require(not J.get("publication_intent"),"Previous publication attempt unresolved")
        base.upload_asset(release,staged_name,new,"application/xml")
        staged=base.release_asset(release,staged_name)
        second=gh("GET","/releases/tags/product-photos").json()
        live=base.release_asset(second,FEED_ASSET)
        require(live["id"]==old_asset["id"] and base.exact_asset_bytes(live)==old,
                "Concurrent modification: original feed changed")
        require(not any(a.get("name")==backup_name for a in second["assets"]),
                "Backup name collision")
        require(base.account_config_fingerprint(base.profile())==profile_fp and
                all(sha(base.public_bytes(u))==h for u,h in other_feeds.items()),
                "Other feed or autoload profile changed")
        J.update(status="publication_intent",publication_intent=True,
                 staged_asset_id=staged["id"],backup_name=backup_name)
        save()
        pipeline.current_main()
        rename_asset(old_asset["id"],backup_name)
        try:
            rename_asset(staged["id"],FEED_ASSET)
        except Exception:
            third=gh("GET","/releases/tags/product-photos").json()
            if not any(a.get("name")==FEED_ASSET for a in third["assets"]):
                rename_asset(old_asset["id"],FEED_ASSET)
            raise
        latest=base.release_asset(gh("GET","/releases/tags/product-photos").json(),FEED_ASSET)
        require(latest["id"]==staged["id"] and
                base.exact_asset_bytes(latest)==new,"Public feed readback mismatch")
        require(base.account_config_fingerprint(base.profile())==profile_fp and
                all(sha(base.public_bytes(u))==h for u,h in other_feeds.items()),
                "Protected account or other feeds changed")

        fresh_draft=json.loads(DRAFT.read_text(encoding="utf-8"))
        require(fresh_draft==d,"Draft changed while processing; do not overwrite")
        fresh_draft["description"]=new_description
        fresh_draft["condition"]="Б/у"
        fresh_draft["publication"]["restored_description_condition_patch"]=str(OUT.relative_to(ROOT))
        pipeline.write_json(DRAFT,fresh_draft)
        J.update(status="published_pending_avito_processing",
            public_feed_verified=True,output_asset_id=latest["id"],
            only_condition_and_description_changed=True,
            all_other_ads_bytes_unchanged=True,
            other_feeds_unchanged=True,account_settings_unchanged=True,
            photo_count_unchanged=True,price_unchanged=True,
            search_x2_preserved=True,manual_regional_minima_preserved=True)
        J.pop("error_type",None);J.pop("error",None)
        save(DRAFT)
    except Exception as exc:
        J["status"]="blocked_or_unverified"
        J["error_type"]=type(exc).__name__
        if isinstance(exc,ValueError):J["error"]=str(exc)[:400]
        save()
        raise SystemExit(1)
if __name__=="__main__":main()
