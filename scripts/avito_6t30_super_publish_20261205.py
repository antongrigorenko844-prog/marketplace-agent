"""Publish ONE owner-requested new 6T30 family listing, preserve all existing XML ads.
Gallery: five exact watermarked photos, stand verification in position three.
Price 11850: Gen1 6-solenoid set only. Other three variants offered by inquiry.
GENERAL MOTORS from owner's explicit instruction. The only 6T30 identifier
already present on owner's active accepted Gen1 Avito row is "6t30".
New promo: 173 region-specific owner price-list minima and search x2;
no guessing fallback and no new fixed budget. No paid XL here.
"""
from __future__ import annotations
import base64,hashlib,json,os,sys,zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));os.chdir(ROOT)
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh,rename_asset
import content_pipeline as cp
import avito_client as av
import requests
KEY="leoparts-avito-6t30-super-20261205-01"
STAGE=ROOT/"data/avito_6t30_super_20261205.xml"
BACK=ROOT/"data/avito_6t30_super_20261205_before.xml"
OUT=ROOT/"data/avito_6t30_super_20261205_result.json"
PHOTO_NAMES=("01-gen1-solenoids.png","02-gen2-solenoids.png","03-stand-verified.png","04-gen1-tcm.png","05-gen2-tcm.png")
PHOTO_BASE="https://raw.githubusercontent.com/antongrigorenko844-prog/marketplace-agent/4b93ca90686e81544cc0fb0b9bf181e4a9bbe88b/photos_avito/6t30-super-20261205/"
TITLE="Соленоиды 6T30 6T40 6T45 и блоки управления"
PRICE="11850"
DESCRIPTION="""Соленоиды и блоки управления АКПП GM 6T30 / 6T40 / 6T45 / 6T50 для двух поколений: Gen1 и Gen2.

Есть четыре варианта:
• комплект соленоидов первого поколения Gen1 — 6 штук;
• комплект соленоидов второго поколения Gen2 — 6 штук;
• электронный блок управления первого поколения Gen1 в сборе с соленоидами;
• электронный блок управления второго поколения Gen2 в сборе с соленоидами.

КАЖДЫЙ СОЛЕНОИД ПРОВЕРЕН НА СТЕНДЕ.
ЭЛЕКТРОННЫЕ БЛОКИ УПРАВЛЕНИЯ — 100% РАБОЧИЕ.

Цена в данном объявлении 11 850 ₽ указана за комплект из шести соленоидов первого поколения Gen1. Остальные варианты можно заказать по согласованию, уточните комплектацию в сообщении. Подберём по VIN и маркировке исходной детали.

LEOPARTS. Отправка по России. Авито Доставка."""
def require(v,msg):
    if not v:raise ValueError(msg)
def sha(x):return hashlib.sha256(x).hexdigest()
def save(state,*extra):
    state["updated_at"]=datetime.now(timezone.utc).isoformat()
    cp.write_json(OUT,state)
    cp.checkpoint([OUT,*extra],live=True)
    print("6T30_SUPER_STATE",json.dumps({k:state.get(k) for k in ("status","feed_id","published_asset_id","image_count","regions_count","error")},ensure_ascii=False),flush=True)
def source_rates():
    q=json.loads((ROOT/"data/avito_two_dq200_regional_minima_20261130.json").read_text())
    require(q.get("file_sha256")=="6c42d21d8dc31b5ec5ba6ea11be91b1de0b0c39612e26951193b8b9ed84fb5ed","Price-list identity changed")
    reg=json.loads(zlib.decompress(base64.b64decode(q["data"])))["r"]
    require(len(reg)==174 and len({x[0] for x in reg})==174,"Incomplete source regions")
    require(any(x[0]=="Москва" and x[2]==690 for x in reg),"Moscow minimum different")
    require(reg[-1][0]=="другой регион","Native fallback missing")
    live=av._request("GET","/cpxpromo/1/getBids/8425207775",retries=1)
    require(live.get("actionTypeID")==5 and live.get("manual",{}).get("minBidPenny")==690,
            "Live active 6T30 Moscow minimum changed: do not override")
    return [(name,new) for name,old,new in reg if name!="другой регион"]
def exact_photos():
    urls=[]
    for name in PHOTO_NAMES:
        data=(ROOT/"photos_avito/6t30-super-20261205"/name).read_bytes()
        require(len(data)>20000 and len(data)<25*1024*1024 and data[:8]==b'\x89PNG\r\n\x1a\n',"Invalid local PNG")
        url=PHOTO_BASE+name
        r=requests.get(url,timeout=45)
        r.raise_for_status()
        require(r.content==data,"Public photo differs: "+name)
        urls.append(url)
    return urls
def ad_xml(addr,urls,rates):
    a=ET.Element("Ad")
    field={
       "Id":KEY,"Address":addr,"Title":TITLE,"Description":DESCRIPTION,"Price":PRICE,
       "Category":"Запчасти и аксессуары","GoodsType":"Запчасти",
       "AdType":"Товар приобретен на продажу","ProductType":"Для автомобилей",
       "SparePartType":"Трансмиссия и привод",
       "TransmissionSparePartType":"Электронное управление КПП",
       "Condition":"Новое","Brand":"GENERAL MOTORS","OEM":"6T30",
       "ListingFee":"Package","AdStatus":"Free",
       "Promo":"Manual","PromoBidcorrectionsPlacement":"2",
    }
    for k,v in field.items():ET.SubElement(a,k).text=v
    photos=ET.SubElement(a,"Images")
    for url in urls:ET.SubElement(photos,"Image",{"url":url})
    opts=ET.SubElement(a,"PromoManualOptions")
    for name,price in rates:
        require(type(price)==int and 200<=price<=690,"Unsafe region bid")
        t=ET.SubElement(opts,"Item")
        ET.SubElement(t,"Region").text=name
        ET.SubElement(t,"Bid").text=str(price)
    require(len(list(opts))==173,"Region count differs")
    return ET.tostring(a,encoding="utf-8")
def main():
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main only")
    cp.current_main()
    state=json.loads(OUT.read_text()) if OUT.exists() else {
        "feed_id":KEY,"status":"prepared","requested":True,
        "price_rub":11850,"paid_services_purchased":0,"other_ads_modified":0}
    require(state.get("feed_id")==KEY,"Changed target scope")
    profile=b.profile()
    require(sum(x.get("feed_url")==b.URL for x in profile["feeds_data"])==1,"Registered XML feed absent")
    fp=b.account_config_fingerprint(profile)
    release=gh("GET","/releases/tags/product-photos").json()
    old=b.release_asset(release,"avito_tools_feed.xml")
    original=b.exact_asset_bytes(old)
    root,original_ads=b.original_ads(original)
    if KEY in original_ads:
        ad=ET.fromstring(original_ads[KEY])
        require(ad.findtext("Price")==PRICE and ad.findtext("Title")==TITLE and
                ad.findtext("Brand")=="GENERAL MOTORS" and
                len(ad.findall("Images/Image"))==5 and
                ad.findtext("PromoBidcorrectionsPlacement")=="2","Published ad differs; no duplicate allowed")
        state.update(status="already_published_feed_verified",published_asset_id=old["id"])
        save(state)
        return
    require(not state.get("publication_intent"),"Prior publish intent unresolved; inspect before retry")
    read=b.autoload_read("/autoload/v2/items/avito_ids",params={"query":KEY})
    require(all(not x.get("avito_id") for x in read.get("items",[]) if x.get("ad_id")==KEY),"Existing Avito ID for new key")
    # Seller address from an existing ACTIVE store item in the stable XML.
    valid=[]
    for k,blob in original_ads.items():
        z=ET.fromstring(blob)
        if z.findtext("Address") and z.findtext("Category")=="Запчасти и аксессуары":
            valid.append(z.findtext("Address"))
    require(valid and len(TITLE)<=50,"Existing address absent or title too long")
    addr=valid[0]
    urls=exact_photos();rates=source_rates()
    new_ad=ad_xml(addr,urls,rates)
    require(original.rstrip().endswith(b"</Ads>"),"XML closing marker missing")
    at=original.rfind(b"</Ads>")
    updated=original[:at]+b'\n'+new_ad+b'\n'+original[at:]
    _,ads=b.original_ads(updated)
    require(set(ads)==set(original_ads)|{KEY} and all(ads[k]==v for k,v in original_ads.items()),"Other ads changed")
    check=ET.fromstring(ads[KEY])
    require([p.get("url") for p in check.findall("Images/Image")]==urls,"Photo ordering differs")
    other={x["feed_url"]:sha(b.public_bytes(x["feed_url"])) for x in profile["feeds_data"] if x["feed_url"]!=b.URL}
    STAGE.write_bytes(updated);BACK.write_bytes(original)
    stage_name="avito_tools_feed.super_6t30_20261205_"+sha(updated)[:16]+".xml"
    backup_name="avito_tools_feed.before_super_6t30_20261205_"+str(old["id"])+".xml"
    state.update(status="validated_not_published",image_count=5,third_image="03-stand-verified.png",
                 regions_count=173,regional_source="owner_20261130_price_list_new_category",
                 regions_moscow_kopecks=690,other_ads_modified=0,price_rub=11850,
                 old_asset_id=old["id"],old_sha=sha(original),new_sha=sha(updated),
                 profile_fp=fp,other_feeds=other)
    save(state,STAGE,BACK)
    b.upload_asset(release,stage_name,updated,"application/xml")
    staged=b.release_asset(gh("GET","/releases/tags/product-photos").json(),stage_name)
    latest=gh("GET","/releases/tags/product-photos").json()
    now=b.release_asset(latest,"avito_tools_feed.xml")
    require(now["id"]==old["id"] and b.exact_asset_bytes(now)==original,"Concurrent asset update")
    require(b.account_config_fingerprint(b.profile())==fp,"Profile changed")
    require(all(sha(b.public_bytes(url))==hash for url,hash in other.items()),"Other registered feed changed")
    require(not any(x.get("name")==backup_name for x in latest["assets"]),"Backup name collision")
    state.update(status="publication_intent",publication_intent=True,staged_asset_id=staged["id"],backup_name=backup_name)
    save(state)
    cp.current_main()
    rename_asset(old["id"],backup_name)
    try:rename_asset(staged["id"],"avito_tools_feed.xml")
    except Exception:
        latest=gh("GET","/releases/tags/product-photos").json()
        if not any(x.get("name")=="avito_tools_feed.xml" for x in latest["assets"]):
            rename_asset(old["id"],"avito_tools_feed.xml")
        raise
    out=b.release_asset(gh("GET","/releases/tags/product-photos").json(),"avito_tools_feed.xml")
    require(out["id"]==staged["id"] and b.exact_asset_bytes(out)==updated,"Published feed differs")
    state.update(status="published_waiting_avito_scheduled_import",published_asset_id=out["id"],
                 public_feed_verified=True,existing_ads_preserved=True,other_feeds_preserved=True)
    save(state)
if __name__=="__main__":
    try:main()
    except Exception as e:
        state=json.loads(OUT.read_text()) if OUT.exists() else {"feed_id":KEY}
        state["status"]="blocked_or_unverified"
        state["error"]=str(e)[:400] if isinstance(e,ValueError) else type(e).__name__
        save(state)
        raise
