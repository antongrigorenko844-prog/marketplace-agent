"""Apply the owner's ordered gallery and shipping weight to the two new exchange listings."""
import hashlib
import io
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

import requests
from PIL import Image
from dq250_exchange_wb_tilda import SKU, TITLE, DESCRIPTION, lookup, note
FINAL_TITLE = "Мехатроник DSG6 DQ250 02E"
FINAL_DESCRIPTION = DESCRIPTION + " Мехатроник восстановлен. Соленоиды проверены на стенде. После сборки мехатроник проверен на автомобиле."
from scripts.dq250_append_gallery_20261126 import similarity
from scripts.leoparts_direct_operation_nov21 import site_records

SITE_UID = "672605533533"
WB_ID = 2457281023


def download(url):
    r = requests.get(url, timeout=35)
    r.raise_for_status()
    return r.content


def image(raw):
    with Image.open(io.BytesIO(raw)) as im:
        return im.convert("RGB")


def matches(gallery, wanted):
    if len(gallery) != len(wanted):
        return False
    try:
        return all(a["url"] == url or similarity(image(download(url)), a["pixels"]) < 14
                   for a, url in zip(wanted, gallery))
    except (requests.RequestException, OSError):
        return False


def assets():
    manifest = json.loads(Path("data/dq250_exchange_media.json").read_text())
    if manifest["sku"] != SKU or len(manifest["media"]) != 2:
        raise ValueError("Unexpected target or gallery")
    media = manifest["media"]
    if len({a["sha256"] for a in media}) != len(media):
        raise ValueError("Duplicate source photos")
    for a in media:
        content = download(a["url"])
        if hashlib.sha256(content).hexdigest() != a["sha256"] or not a["url"].startswith("https://"):
            raise ValueError("Photo checksum mismatch")
        a["pixels"] = image(content)
        a["jpeg"] = io.BytesIO()
        a["pixels"].save(a["jpeg"], format="JPEG", quality=90, optimize=True)
    return media


def site_gallery(row):
    v = row.get("gallery") or []
    if isinstance(v, str):
        v = json.loads(v)
    return [r if isinstance(r, str) else next(r[k] for k in ("img","url","original","src","large")
                if isinstance(r.get(k),str) and r[k].startswith("https://")) for r in v]


def site_row():
    row = lookup(site_records().values(),"sku","title")
    if not row or str(row["uid"]) != SITE_UID or row.get("externalid",row.get("external_id")) != SKU or row["title"] not in (TITLE, FINAL_TITLE) or Decimal(str(row["price"])) != 29500:
        raise ValueError("Tilda target mismatch")
    return row


def tilda(wanted, apply):
    import tilda_commerceml as tc
    from scripts.tilda_price_pipeline_v1 import create_price_only_xml
    row = site_row()
    gallery = site_gallery(row)
    have = matches(gallery,wanted)
    if gallery and not have:
        raise ValueError("Tilda gallery already has unrelated media")
    protected = {k:row.get(k) for k in ("uid","sku","price")}
    required_pack = {"pack_m":8000,"pack_x":250,"pack_y":250,"pack_z":250}
    def pack_correct(row):
        return all(Decimal(str(row.get(k) or 0))==v for k,v in required_pack.items())
    def text_correct(row):
        return row["title"] == FINAL_TITLE and FINAL_DESCRIPTION in str(row.get("text") or "") + " " + str(row.get("descr") or "")
    if (not have or not pack_correct(row) or not text_correct(row) or str(row.get("quantity")) != "10") and apply:
        imp, off = create_price_only_xml({SKU:{"externalid":SKU,"title":FINAL_TITLE,"new_price":0}})
        a,b = ET.fromstring(imp),ET.fromstring(off)
        product = a.find("./Каталог/Товары/Товар")
        offer = b.find("./ПакетПредложений/Предложения/Предложение")
        offer.remove(offer.find("Цены"))
        ET.SubElement(offer,"Количество").text="10"
        classifier = ET.Element("Классификатор")
        a.insert(0,classifier)
        ET.SubElement(classifier,"Ид").text=tc.CLASSIFIER_ID
        props=ET.SubElement(classifier,"Свойства")
        values=ET.SubElement(product,"ЗначенияСвойств")
        ET.SubElement(product,"Описание").text=FINAL_DESCRIPTION
        for prop_id, name, prop_value in (
                ("ddbfa7ad-b9db-4085-90b0-8568f14141b6","Вес","8000"),
                ("76673a83-1d9d-4054-a333-046009576745","Длина","250"),
                ("b2b9ebc6-e66a-4318-8bf1-6dab581cdd71","Ширина","250"),
                ("de168259-2be8-47d3-8cd2-4c69db8d1664","Высота","250")):
            prop=ET.SubElement(props,"Свойство")
            for k,v in (("Ид",prop_id),("Наименование",name),("ТипЗначений","Число")):
                ET.SubElement(prop,k).text=v
            value=ET.SubElement(values,"ЗначенияСвойства")
            ET.SubElement(value,"Ид").text=prop_id
            ET.SubElement(value,"Значение").text=prop_value
        files=[]
        if not have:
            for pos,asset in enumerate(wanted,1):
                fname=f"import_files/dq250_boardless_{pos}_{asset['sha256'][:10]}.jpg"
                ET.SubElement(product,"Картинка").text=fname
                files.append((fname,asset["jpeg"].getvalue()))
        payloads=[ET.tostring(x,encoding="utf-8",xml_declaration=True).decode() for x in (a,b)]
        if (any('СодержитТолькоИзменения="true"' not in x or "<Цены>" in x for x in payloads)
                or [(x.findtext("Ид"),x.findtext("Количество")) for x in b.iter("Предложение")] != [(SKU,"10")]):
            raise ValueError("Unsafe import scope")
        out=tc.push(os.environ["TILDA_COMMERCEML_URL"],os.environ["TILDA_COMMERCEML_USER"],
                    os.environ["TILDA_COMMERCEML_PASSWORD"],*payloads,image_files=files)
        note("site_media_submit",steps=len(out))
    for delay in (0,4,8,16,25):
        time.sleep(delay)
        row=site_row()
        gallery=site_gallery(row)
        if matches(gallery,wanted):
            weight=row.get("pack_m")
            note("site_media_verified",uid=row["uid"],gallery=gallery,weight=weight,
                 edition_weights=[e.get("pack_m") for e in (row.get("editions") or [])],
                 chars=row.get("characteristics"),price=row["price"],quantity=row.get("quantity"),
                 pack={k:row.get(k) for k in required_pack},description_verified=text_correct(row))
            if any(row.get(k)!=v for k,v in protected.items()):
                raise ValueError("Unexpected changes to Tilda product fields")
            if text_correct(row) and pack_correct(row) and str(row.get("quantity")) == "10":
                return
    raise ValueError("Tilda gallery or weight requires further readback")


def wildberries(wanted, apply):
    import wb_client as wb
    def read():
        row=lookup(wb.list_cards(),"vendorCode","title")
        if not row or row["nmID"]!=WB_ID or row["title"] not in (TITLE, FINAL_TITLE) or row["description"] not in (DESCRIPTION,FINAL_DESCRIPTION):
            raise ValueError("Unexpected WB identity")
        return row
    row=read()
    def info_correct(row):
        expected={"width":25,"length":25,"height":25,"weightBrutto":8}
        return (row["title"]==FINAL_TITLE and row["description"]==FINAL_DESCRIPTION and
                all(Decimal(str((row.get("dimensions") or {}).get(k) or 0))==v for k,v in expected.items()))
    if not info_correct(row) and apply:
        attrs=[{"id":ch["id"],"value":ch["value"]} for ch in row["characteristics"]]
        condition_fields=[ch for ch in wb.get_subject_characteristics(int(row["subjectID"]))
                          if str(ch.get("name") or "").casefold() == "состояние товара" and ch.get("charcID")]
        if len(condition_fields)==1 and condition_fields[0].get("charcType")==1:
            cid=condition_fields[0]["charcID"]
            attrs=[x for x in attrs if x["id"]!=cid]+[{"id":cid,"value":["восстановленный"]}]
        note("wb_condition_fields", fields=[(ch.get("name"),ch.get("charcID"),ch.get("charcType")) for ch in condition_fields])
        payload={k:row[k] for k in ("nmID","vendorCode","title","brand","kizMarked","wholesale","gtin","documents") if k in row}
        payload["title"]=FINAL_TITLE
        payload["description"]=FINAL_DESCRIPTION
        payload["characteristics"]=attrs
        payload["sizes"]=[{k:size[k] for k in ("chrtID","techSize","wbSize","skus") if k in size} for size in row["sizes"]]
        payload["dimensions"]={"length":25,"height":25,"width":25,"weightBrutto":8}
        ack=wb._request("POST",wb.config.wb_content_base,"/content/v2/cards/update",[payload],retries=1)
        note("wb_content_submit",response=ack)
        if ack.get("error"):
            raise ValueError("WB rejected description or dimensions")
    sizes = row.get("sizes") or []
    if len(sizes) != 1 or not sizes[0].get("chrtID"):
        raise ValueError("Ambiguous WB stock identifier")
    cid = int(sizes[0]["chrtID"])
    wh = os.environ["WB_WAREHOUSE_ID"]
    if not wh.isdigit():
        raise ValueError("Invalid WB stock warehouse")
    stockpath = f"/api/v3/stocks/{wh}"
    def stock():
        reply=wb._request("POST",wb.config.wb_marketplace_base,stockpath,{"chrtIds":[cid]})
        vals=[v for v in reply.get("stocks",[]) if int(v.get("chrtId") or v.get("chrtID") or 0)==cid]
        return int(vals[0]["amount"]) if len(vals)==1 else None
    if stock() != 10 and apply:
        wb._request("PUT",wb.config.wb_marketplace_base,stockpath,{"stocks":[{"chrtId":cid,"amount":10}]},retries=1)
        note("wb_fbs_stock_submit", chrtID=cid, quantity=10)
    if row.get("video"):
        raise ValueError("Existing video requires preservation")
    gallery=[g["big"] for g in row.get("photos") or []]
    if gallery and not matches(gallery,wanted):
        raise ValueError("WB gallery already contains unrelated media")
    if not gallery and apply:
        result=wb.update_media(WB_ID,[a["url"] for a in wanted],retries=1)
        note("wb_media_submit",response=result)
        if result.get("error"):
            raise ValueError("WB rejected media")
    for delay in (0,4,7,10,15,25,35,45):
        time.sleep(delay)
        row=read()
        gallery=[g["big"] for g in row.get("photos") or []]
        if matches(gallery,wanted) and info_correct(row) and stock()==10:
            prices=[p for p in wb.get_prices() if p.get("nmID")==WB_ID and p.get("vendorCode")==SKU]
            if (len(prices)!=1 or not prices[0].get("sizes") or
                    any(Decimal(str(x.get("discountedPrice") or 0))!=29500 for x in prices[0]["sizes"])):
                raise ValueError("WB final price differs")
            note("wb_media_verified",price=29500,nmID=row["nmID"],gallery=gallery,dimensions=row["dimensions"],description=row["description"],fbs_stock=10)
            return
    note("wb_media_readback",nmID=WB_ID,gallery=gallery)
    raise ValueError("WB gallery not visible yet")


if __name__=="__main__":
    channel,mode=sys.argv[1:]
    if mode not in {"apply","verify"}:
        raise ValueError("Invalid mode")
    {"tilda":tilda,"wb":wildberries}[channel](assets(),mode=="apply")
