"""Publish the approved DQ250 offer; collapse redundant 6T30 promo cities only against Avito's native geography."""
import os,sys,json,re,hashlib,base64,zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from datetime import datetime,timezone
import requests
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as cp
KEY="dq250-02e-bez-platy"
SIX="leoparts-avito-6t30-super-20261205-01"
OUT=ROOT/"data/avito_dq250_publish_20261205_result.json"
GEO=ROOT/"data/avito_6t30_geo_collapse_20261205_result.json"
PUB=ROOT/"data/avito_6t30_super_20261205_result.json"
def check(c,m):
    if not c:raise ValueError(m)
def sha(x):return hashlib.sha256(x).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def save(s,*paths):
    s["updated_at_utc"]=now();cp.write_json(OUT,s);cp.checkpoint([OUT,*paths],live=True)
    print("DQ250_PUBLISH",json.dumps(s,ensure_ascii=False),flush=True)
def geography_options(ad):
    old=ad.find("PromoManualOptions")
    check(old is not None,"6T30 promo options absent")
    source=json.loads((ROOT/"data/avito_two_dq200_regional_minima_20261130.json").read_text())
    rates=json.loads(zlib.decompress(base64.b64decode(source["data"])))["r"]
    rates={n:new for n,used,new in rates if n!="другой регион"}
    existing={x.findtext("Region"):int(x.findtext("Bid")) for x in old}
    check(existing==rates,"6T30 source rates differ; do not alter")
    geo_state={"mode":"read_only_native_geo_validation","covered_tariff_locations":len(rates)}
    root=None
    for url in ("https://autoload.avito.ru/format/Locations.xml","http://autoload.avito.ru/format/Locations.xml"):
        try:
            response=requests.get(url,timeout=20);response.raise_for_status()
            parsed=ET.fromstring(response.content)
            check(any(x.tag.split("}")[-1]=="Region" for x in parsed.iter()),"Native Region nodes absent")
            root=parsed;geo_state.update(source_url=url,source_sha256=sha(response.content));break
        except Exception as ex:geo_state.setdefault("attempt_errors",[]).append(type(ex).__name__)
    if root is None:
        geo_state["status"]="blocked_native_geography_unavailable";cp.write_json(GEO,geo_state)
        print("SIX_GEO",json.dumps(geo_state,ensure_ascii=False),flush=True);return None,geo_state
    def name(e):return e.get("Name") or e.get("name") or e.findtext("Name") or e.findtext("name")
    regions={};cities={}
    for region in root.iter():
        if region.tag.split("}")[-1]!="Region":continue
        parent=name(region)
        if not parent:continue
        regions[parent]=True
        for city in region.iter():
            if city.tag.split("}")[-1]=="City" and name(city):
                cities.setdefault(name(city),set()).add(parent)
    retained={};covered={}
    for location,bid in rates.items():
        if location in regions or location in ("Москва","Санкт-Петербург"):
            retained[location]=bid;continue
        parents=cities.get(location,set())
        if parents and all(p in rates and p in regions and rates[p]==bid for p in parents):
            covered[location]=sorted(parents)
        else:retained[location]=bid
    check(0<len(retained)<=100,"Cannot preserve exact coverage within 100 native locations")
    check(all(all(p in retained and retained[p]==rates[city] for p in parents) for city,parents in covered.items()),"City-parent tariff mismatch")
    check(set(retained)|set(covered)==set(rates),"Location coverage lost")
    check(retained.get("Москва")==690,"Moscow tariff changed")
    opts=ET.Element("PromoManualOptions")
    for location,bid in retained.items():
        item=ET.SubElement(opts,"Item");ET.SubElement(item,"Region").text=location;ET.SubElement(item,"Bid").text=str(bid)
    geo_state.update(status="native_geo_verified",promo_options_count=len(retained),retained=retained,city_parent_coverage=covered)
    cp.write_json(GEO,geo_state)
    print("SIX_GEO",json.dumps(geo_state,ensure_ascii=False),flush=True)
    return ET.tostring(opts,encoding="utf-8"),geo_state
def main():
    check(os.environ.get("GITHUB_REF")=="refs/heads/main","Main only")
    cp.current_main()
    s=json.loads(OUT.read_text()) if OUT.exists() else {"feed_id":KEY,"owner_approved_oem":"02E325025","price_rub":29500,"other_ads_modified":0,"forced_imports":0,"paid_services_purchased":0}
    profile=b.profile();fp=b.account_config_fingerprint(profile)
    release=gh("GET","/releases/tags/product-photos").json()
    old=b.release_asset(release,"avito_tools_feed.xml");original=b.exact_asset_bytes(old)
    _,ads=b.original_ads(original);check(SIX in ads,"Published 6T30 missing")
    if KEY in ads:
        node=ET.fromstring(ads[KEY]);check(node.findtext("Price")=="29500" and node.findtext("OEM")=="02E325025","Existing DQ250 differs")
        s.update(status="already_in_registered_feed",public_feed_verified=True,published_asset_id=old["id"]);save(s);return
    check(not s.get("publication_intent"),"Unresolved prior DQ250 publication intent")
    for query in (KEY,KEY+"-av"):
        mapping=b.autoload_read("/autoload/v2/items/avito_ids",params={"query":query})
        check(not any(x.get("avito_id") for x in mapping.get("items",[]) if x.get("ad_id")==query),"DQ250 already bound; no duplicate")
    draft=json.loads((ROOT/"drafts/dq250_02e_bez_platy_exchange_intake_20261205.json").read_text())
    check(draft.get("owner_approved") and draft["prices"]["avito"]==29500 and draft["exchange_required"] and not draft["control_board_included"],"Approved DQ250 terms changed")
    check(draft.get("oem")=="02E325025","Owner OEM absent")
    cover_path="photos_avito/dq250-02e-bez-platy-20261205/01-cover.png"
    media=(ROOT/cover_path).read_bytes();check(media[:8]==b"\x89PNG\r\n\x1a\n" and 20000<len(media)<25*1024*1024,"Invalid watermarked cover")
    cover="https://raw.githubusercontent.com/antongrigorenko844-prog/marketplace-agent/"+os.environ["GITHUB_SHA"]+"/"+cover_path
    response=requests.get(cover,timeout=40);response.raise_for_status();check(response.content==media,"Cover source differs")
    reference=ET.fromstring(ads["leoparts-avito-dq200-no-exchange-34900-20261203-01"])
    address=reference.findtext("Address");check(address,"Seller address missing")
    title="Мехатроник DSG6 DQ250 02E на обмен без платы"
    description=draft["description"]+"\n\nНомер детали для подбора: 02E325025. Цена 29 500 ₽ — на обмен на ваш старый мехатроник DQ250. Электронная плата не входит. Перед покупкой сверьте номер и исполнение узла. LEOPARTS. Отправка по России."
    ad=ET.Element("Ad")
    fields={"Id":KEY,"Address":address,"Title":title,"Description":description,"Price":"29500","Category":"Запчасти и аксессуары","GoodsType":"Запчасти","AdType":"Товар приобретен на продажу","ProductType":"Для автомобилей","SparePartType":"Трансмиссия и привод","TransmissionSparePartType":"Электронное управление КПП","Condition":"Б/у","OEM":"02E325025","ListingFee":"Package","AdStatus":"Free"}
    for k,v in fields.items():ET.SubElement(ad,k).text=v
    images=ET.SubElement(ad,"Images");ET.SubElement(images,"Image",{"url":cover})
    addition=ET.tostring(ad,encoding="utf-8");check(len(title)<=50,"Title too long")
    changed=original;geo_status=None
    try:
        opts,geo_status=geography_options(ET.fromstring(ads[SIX]))
        if opts is not None:
            before=ads[SIX]
            replaced,count=re.subn(b"<PromoManualOptions>.*?</PromoManualOptions>",lambda m:opts,before,count=1,flags=re.S)
            check(count==1,"One regional block expected")
            check(ET.fromstring(replaced).findtext("PromoBidcorrectionsPlacement")=="2","Search multiplier changed")
            changed=changed.replace(before,replaced,1)
    except Exception as ex:
        geo_status={"status":"blocked_native_geo_validation","error_type":type(ex).__name__,"error":str(ex)[:180] if isinstance(ex,ValueError) else ""}
        cp.write_json(GEO,geo_status);print("SIX_GEO",json.dumps(geo_status,ensure_ascii=False),flush=True)
    at=changed.rfind(b"</Ads>");check(at>=0,"Feed close absent")
    changed=changed[:at]+b"\n"+addition+b"\n"+changed[at:]
    _,after=b.original_ads(changed)
    check(set(after)==set(ads)|{KEY},"Unexpected ad set change")
    check(all(after[k]==v for k,v in ads.items() if k!=SIX),"Unrelated existing ad changed")
    check(after[SIX]==ads[SIX] or geo_status.get("status")=="native_geo_verified","Unverified 6T30 change")
    others={x["feed_url"]:sha(b.public_bytes(x["feed_url"])) for x in profile["feeds_data"] if x["feed_url"]!=b.URL}
    stage="avito_tools_feed.dq250_20261205_"+sha(changed)[:16]+".xml"
    backup="avito_tools_feed.before_dq250_20261205_"+str(old["id"])+".xml"
    s.update(status="validated_not_published",old_asset_id=old["id"],old_sha=sha(original),new_sha=sha(changed),photo_count=1,watermarked_cover=True,promotion_fix=geo_status)
    save(s,GEO)
    b.upload_asset(release,stage,changed,"application/xml")
    fresh=gh("GET","/releases/tags/product-photos").json();staged=b.release_asset(fresh,stage);current=b.release_asset(fresh,"avito_tools_feed.xml")
    check(current["id"]==old["id"] and b.exact_asset_bytes(current)==original,"Concurrent feed change")
    check(b.account_config_fingerprint(b.profile())==fp,"Profile changed")
    check(all(sha(b.public_bytes(url))==digest for url,digest in others.items()),"Other feed changed")
    check(not any(x.get("name")==backup for x in fresh["assets"]),"Backup exists")
    s.update(status="publication_intent",publication_intent=True,staged_asset_id=staged["id"],backup_name=backup);save(s,GEO)
    cp.current_main();rename_asset(old["id"],backup)
    try:rename_asset(staged["id"],"avito_tools_feed.xml")
    except Exception:
        fresh=gh("GET","/releases/tags/product-photos").json()
        if not any(x.get("name")=="avito_tools_feed.xml" for x in fresh["assets"]):rename_asset(old["id"],"avito_tools_feed.xml")
        raise
    final=b.release_asset(gh("GET","/releases/tags/product-photos").json(),"avito_tools_feed.xml")
    check(final["id"]==staged["id"] and b.exact_asset_bytes(final)==changed,"Public readback differs")
    s.update(status="feed_published_waiting_avito_import",published_asset_id=final["id"],public_feed_verified=True,existing_ads_preserved=True,other_feeds_preserved=True)
    paths=[GEO]
    if geo_status and geo_status.get("status")=="native_geo_verified":
        pub=json.loads(PUB.read_text());pub.update(promo_options_count=geo_status["promo_options_count"],covered_tariff_locations=173,promotion_fix_status="corrected_feed_waiting_avito_import")
        cp.write_json(PUB,pub);paths.append(PUB)
    save(s,*paths)
if __name__=="__main__":main()
