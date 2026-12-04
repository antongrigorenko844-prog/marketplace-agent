"""Reopen only the Bosch DQ200 seller offer at the shared physical quantity."""
import json
import os
import sys
import time
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.leoparts_bosch_stock_5_publish_20261202 import (
    SKU, TARGET, WB_NMID, WB_BC, WB_WAREHOUSE, wildberries,
)
from scripts.leoparts_direct_operation_nov21 import site_records

SITE_UID = "353312992873"


def note(event,**details):
    print("BOSCH_EXACT", json.dumps({"event":event,**details},ensure_ascii=False),flush=True)


def wb_check():
    import wb_client as wb
    summary=wildberries()
    if summary.get("stock_after")!=5:
        raise ValueError("WB exact FBS stock readback is not five")
    cards=[x for x in wb.list_cards() if x.get("vendorCode")==SKU]
    if len(cards)!=1 or cards[0].get("nmID")!=WB_NMID or not cards[0].get("photos") or "bosch" not in cards[0]["title"].casefold() or cards[0].get("isDeleted"):
        raise ValueError("WB card identity/active status changed")
    p=[x for x in wb.get_prices() if x.get("nmID")==WB_NMID and x.get("vendorCode")==SKU]
    note("wb_verified",card=WB_NMID,title=cards[0]["title"],stock=summary,
         prices=p[0].get("sizes") if len(p)==1 else None,
         url=f"https://www.wildberries.ru/catalog/{WB_NMID}/detail.aspx")


def site():
    import tilda_commerceml as tc
    from scripts.tilda_price_pipeline_v1 import create_price_only_xml
    def read():
        matches=[v for v in site_records().values() if v.get("sku")==SKU]
        if len(matches)!=1:
            raise ValueError("Exact Tilda seller SKU ambiguous")
        r=matches[0]
        editions=r.get("editions") or []
        if (str(r.get("uid"))!=SITE_UID or r.get("externalid")!=SKU or "bosch" not in r["title"].casefold()
                or len(editions)!=1 or editions[0].get("sku")!=SKU or str(editions[0].get("uid"))!=SITE_UID):
            raise ValueError("Tilda identity or edition has changed")
        return r
    def stock(row):
        return [str(row.get("quantity")),str(row["editions"][0].get("quantity"))]
    def snapshot(row):
        return {k:row.get(k) for k in ("uid","sku","title","descr","text","gallery","price","priceold","pack_x","pack_y","pack_z","pack_m","url","externalid")}
    before=read()
    note("site_before",uid=before["uid"],stock=stock(before),price=before["price"],title=before["title"],url=before.get("url"))
    writes=0
    if stock(before)!=["5","5"]:
        if not all(x.isdigit() for x in stock(before)) or len(set(stock(before)))!=1:
            raise ValueError("Unexpected Tilda quantities: preserve editions")
        imp,off=create_price_only_xml({SKU:{"externalid":SKU,"title":before["title"],"new_price":0}})
        a,b=ET.fromstring(imp),ET.fromstring(off)
        pack=b.find("ПакетПредложений")
        pack.remove(pack.find("ТипыЦен"))
        offer=pack.find("./Предложения/Предложение")
        offer.remove(offer.find("Цены"))
        ET.SubElement(offer,"Количество").text=str(TARGET)
        serialize=lambda x:ET.tostring(x,encoding="utf-8",xml_declaration=True).decode()
        imp,off=serialize(a),serialize(b)
        if (any('СодержитТолькоИзменения="true"' not in x for x in (imp,off)) or
            any(x in imp+off for x in ("<Цены>","<Цены ","ЦенаЗаЕдиницу","<Описание>","<Картинка>","<ПометкаУдаления>")) or
            [x.findtext("Ид") for x in a.iter("Товар")]!=[SKU] or
            [(x.findtext("Ид"),x.findtext("Количество")) for x in b.iter("Предложение")]!=[(SKU,"5")]):
            raise ValueError("Scope of Tilda import too broad")
        ack=tc.push(os.environ["TILDA_COMMERCEML_URL"],os.environ["TILDA_COMMERCEML_USER"],os.environ["TILDA_COMMERCEML_PASSWORD"],imp,off)
        writes=1
        note("site_submitted",steps=len(ack))
    for delay in (0,4,8,12,20,30):
        time.sleep(delay)
        now=read()
        if snapshot(now)!=snapshot(before):
            raise ValueError("A non-stock Tilda field changed")
        if stock(now)==["5","5"]:
            note("site_verified",uid=SITE_UID,title=now["title"],url=now["url"],price=now["price"],stock=stock(now),writes=writes)
            return
    note("site_last_readback",stock=stock(now))
    raise ValueError("Tilda did not reflect confirmed stock yet")

if __name__=="__main__":
    {"wb":wb_check,"tilda":site}[sys.argv[1]]()
