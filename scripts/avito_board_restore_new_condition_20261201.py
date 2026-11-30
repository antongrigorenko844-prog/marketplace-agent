"""Restore Avito №8580863654 Condition=Новое as explicitly requested.
Owner's restored-original-and-car-tested description remains byte-for-byte.
Only one XML <Condition> element changes; every other Ad, photo, title, price,
regional manual bid, x2 boost and XL service is preserved.
"""
from __future__ import annotations
import json,os,re,hashlib,sys
from pathlib import Path
from xml.etree import ElementTree as ET
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as base
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as pipeline
FID="leoparts-avito-electronic-boards-20261127-01"
AVITO_ID=8580863654
ASSET="avito_tools_feed.xml"
DRAFT=ROOT/"drafts/avito_electronic_boards_20261127.json"
OUT=ROOT/"data/avito_boards_condition_new_20261201_result.json"
OLD=ROOT/"data/avito_boards_condition_new_20261201_before.xml"
NEW=ROOT/"data/avito_boards_condition_new_20261201.xml"
EXPECTED="Все перечисленные платы — ОРИГИНАЛЬНЫЕ, восстановленные в заводских условиях и протестированные на автомобиле."
TITLE="Электронная плата мехатроника DQ200 DSG7 0AM927769D/E/F/G/K"
J={}
def require(b,m):
    if not b:raise ValueError(m)
def digest(b):return hashlib.sha256(b).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def save(*files):
    J["updated_utc"]=now()
    pipeline.write_json(OUT,J)
    pipeline.checkpoint([OUT,*files],live=True)
    print("AVITO_BOARD_NEW_STATE",J.get("status"),flush=True)
def verify_binding():
    data=base.autoload_read("/autoload/v2/items/avito_ids",params={"query":FID})
    rows=[x for x in data.get("items",[]) if x.get("ad_id")==FID]
    require(len(rows)==1 and str(rows[0].get("avito_id"))==str(AVITO_ID),
            "Exact source ad and Avito binding mismatch")
def make(raw):
    _,ads=base.original_ads(raw)
    require(FID in ads,"Exact board ad missing")
    before=ads[FID]
    ad=ET.fromstring(before)
    require(ad.findtext("Id")==FID and ad.findtext("Condition")=="Б/у",
            "Expected old condition not present")
    require(ad.findtext("Title")==TITLE and ad.findtext("Price")=="36500" and
            ad.findtext("ListingFee")=="Package" and ad.findtext("AdStatus")=="Free",
            "Unexpected identity, title or protected price")
    desc=ad.findtext("Description","")
    require(desc.count(EXPECTED)==1 and "Все перечисленные платы новые." not in desc,
            "Expected accurate restored description differs")
    require(len(ad.findall("Images/Image"))==18 and
            ad.findtext("Promo")=="Manual" and
            len(ad.findall("PromoManualOptions/Item"))==173 and
            ad.findtext("PromoBidcorrectionsPlacement")=="2",
            "Gallery, region pricing or search promotion changed")
    rx=rb"<Condition(?:\s[^>]*)?>.*?</Condition>"
    matches=list(re.finditer(rx,before,re.S))
    require(len(matches)==1,"Condition element nonunique")
    element=ET.Element("Condition");element.text="Новое"
    edited=before[:matches[0].start()]+ET.tostring(element,encoding="utf-8")+before[matches[0].end():]
    expected_before=before[:matches[0].start()]+b"<Condition/>"+before[matches[0].end():]
    second=re.sub(rx,b"<Condition/>",edited,count=1,flags=re.S)
    require(second==expected_before,"Some other bytes of ad changed")
    after=raw.replace(before,edited,1)
    _,updated=base.original_ads(after)
    require(set(updated)==set(ads) and len(updated)==len(ads) and
            all(updated[k]==v for k,v in ads.items() if k!=FID),
            "Other Avito ad modified")
    a=ET.fromstring(updated[FID])
    require(a.findtext("Condition")=="Новое" and
            a.findtext("Description")==desc and
            a.findtext("Price")=="36500" and
            a.findtext("PromoBidcorrectionsPlacement")=="2" and
            len(a.findall("PromoManualOptions/Item"))==173 and
            [x.get("url") for x in a.findall("Images/Image")]==
            [x.get("url") for x in ad.findall("Images/Image")],
            "Protected field altered")
    return after
def main():
    global J
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main only")
    pipeline.current_main()
    J=(json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else
       {"status":"initial","avito_id":AVITO_ID,"feed_id":FID,"owner_request":"Keep Новое",
        "seller_writes":0,"paid_promotion_writes":0,"other_ads_writes":0,
        "description_changes":0,"photo_changes":0,"product_price_changes":0})
    require(J["avito_id"]==AVITO_ID and J["feed_id"]==FID and
            not J.get("publication_intent"),"Earlier attempt or target mismatch")
    try:
        draft=json.loads(DRAFT.read_text(encoding="utf-8"))
        require(draft.get("draft_id")==FID and draft.get("condition")=="Б/у" and
                draft.get("title")==TITLE and draft.get("price_rub")==36500 and
                EXPECTED in draft.get("description",""),
                "Canonical draft changed unexpectedly")
        verify_binding()
        account=base.profile()
        require(sum(x.get("feed_url")==base.URL for x in account["feeds_data"])==1,
                "Registered tools feed missing")
        acc_fp=base.account_config_fingerprint(account)
        rel=gh("GET","/releases/tags/product-photos").json()
        oldasset=base.release_asset(rel,ASSET)
        before=base.exact_asset_bytes(oldasset)
        after=make(before)
        other_feeds={x["feed_url"]:digest(base.public_bytes(x["feed_url"]))
                     for x in account["feeds_data"] if x["feed_url"]!=base.URL}
        OLD.write_bytes(before);NEW.write_bytes(after)
        J.update(status="validated_condition_only",
                 previous_condition="Б/у",new_condition="Новое",
                 old_asset_id=oldasset["id"],old_sha256=digest(before),
                 new_sha256=digest(after),other_ads_byte_identical=True,
                 account_fingerprint=acc_fp,other_feed_hashes=other_feeds,
                 accurate_restored_description_unchanged=True)
        save(OLD,NEW)
        stage_name="avito_tools_feed.condition_new_20261201_"+digest(after)[:16]+".xml"
        backup_name="avito_tools_feed.before_condition_new_20261201_"+str(oldasset["id"])+".xml"
        base.upload_asset(rel,stage_name,after,"application/xml")
        stage=base.release_asset(rel,stage_name)
        fresh=gh("GET","/releases/tags/product-photos").json()
        latest=base.release_asset(fresh,ASSET)
        require(latest["id"]==oldasset["id"] and
                base.exact_asset_bytes(latest)==before and
                not any(x.get("name")==backup_name for x in fresh["assets"]),
                "Concurrent change or backup name collision")
        require(base.account_config_fingerprint(base.profile())==acc_fp and
                all(digest(base.public_bytes(u))==h for u,h in other_feeds.items()),
                "Other feed or profile changed")
        J.update(status="publication_intent",publication_intent=True,
                 staged_asset_id=stage["id"],backup_name=backup_name)
        save()
        pipeline.current_main()
        rename_asset(oldasset["id"],backup_name)
        try:rename_asset(stage["id"],ASSET)
        except Exception:
            check=gh("GET","/releases/tags/product-photos").json()
            if not any(x.get("name")==ASSET for x in check["assets"]):
                rename_asset(oldasset["id"],ASSET)
            raise
        published=base.release_asset(gh("GET","/releases/tags/product-photos").json(),ASSET)
        require(published["id"]==stage["id"] and
                base.exact_asset_bytes(published)==after and
                base.account_config_fingerprint(base.profile())==acc_fp and
                all(digest(base.public_bytes(u))==h for u,h in other_feeds.items()),
                "Published content/profile/other feeds differ")
        reread=json.loads(DRAFT.read_text(encoding="utf-8"))
        require(reread==draft,"Draft changed during publication")
        draft["condition"]="Новое"
        draft["publication"]["new_condition_restore"]="data/avito_boards_condition_new_20261201_result.json"
        pipeline.write_json(DRAFT,draft)
        J.update(status="published_pending_avito_processing",
                 verified_public_feed=True,all_other_ads_byte_identical=True,
                 profile_unchanged=True,other_feeds_unchanged=True,
                 only_condition_changed=True,restored_description_preserved=True,
                 output_asset_id=published["id"])
        J.pop("error",None);J.pop("error_type",None)
        save(DRAFT)
    except Exception as exc:
        J["status"]="blocked_or_unverified"
        J["error_type"]=type(exc).__name__
        if isinstance(exc,ValueError):J["error"]=str(exc)[:300]
        save()
        raise SystemExit(1)
if __name__=="__main__":main()
