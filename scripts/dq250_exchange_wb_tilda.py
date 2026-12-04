"""Create/verify one DQ250 exchange offer on WB or Tilda. No positive stock or unverified product data."""
import html
import json
import os
import re
import sys
import time
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SKU = "dq250-02e-bez-platy"
TITLE = "Мехатроник DSG6 DQ250 02E без электронной платы"
DESCRIPTION = (
    "Мехатроник DSG6 DQ250 (02E) продаётся на обмен. Покупатель передаёт свой старый мехатроник DQ250. "
    "Электронная плата в комплект не входит. Перед заказом сверьте маркировку вашего узла. "
    "На мехатроник предоставляется гарантия."
)
PRICE = 29500


def note(step, **facts):
    print("DQ250_EXCHANGE", json.dumps({"step": step, **facts}, ensure_ascii=False), flush=True)


def lookup(rows, codefield, titlefield):
    rows = list(rows)
    matching = [x for x in rows if str(x.get(codefield)).lower() == SKU]
    if len(matching) > 1:
        raise ValueError("Duplicate vendor SKU")
    for row in rows:
        title = str(row.get(titlefield, "")).lower()
        if (row not in matching and re.search(r"dq\s*250|dsg\s*6|\b02e\b", title)
                and "мехатроник" in title and re.search(r"без\s+(электронной\s+)?платы", title)):
            raise ValueError("Existing board-free DQ250 under a different SKU: " + str(row.get(codefield)))
    return matching[0] if matching else None


def wildberries(apply):
    import wb_client as wb
    cards = wb.list_cards()
    if not any(x.get("nmID") == 1949822305 and x.get("subjectID") == 7845 for x in cards):
        raise ValueError("Unexpected WB catalogue or subject")
    row = lookup(cards, "vendorCode", "title")
    if not row and apply:
        variant = {"vendorCode": SKU, "title": TITLE, "description": DESCRIPTION,
                   "characteristics": [{"id": 5023, "value": ["DQ250"]},
                                       {"id": 378533, "value": ["Мехатроник без электронной платы — 1 шт."]}],
                   "sizes": [{"price": PRICE}]}
        answer = wb.create_cards(7845, [variant], retries=1)
        note("wb_submission", response=answer)
        if answer.get("error"):
            raise ValueError("WB rejected card")
    for delay in (0, 4, 9, 15, 22, 28):
        if row:
            break
        time.sleep(delay)
        row = lookup(wb.list_cards(), "vendorCode", "title")
        if not row:
            errors = [e for e in wb.get_upload_errors() if SKU in json.dumps(e, ensure_ascii=False)]
            if errors:
                note("wb_errors", details=errors[:2])
                raise ValueError("WB validation failed")
    if not row:
        raise ValueError("WB card not found on readback")
    if row["title"] != TITLE or row["description"] != DESCRIPTION:
        raise ValueError("WB card contents differ")
    nid = int(row["nmID"])
    note("wb_card", nmID=nid, sku=SKU, title=row["title"], description=row["description"],
         photos=len(row.get("photos") or []), url=f"https://www.wildberries.ru/catalog/{nid}/detail.aspx")
    for delay in (0, 6, 12, 18, 25):
        time.sleep(delay)
        prices = [p for p in wb.get_prices() if p.get("nmID") == nid]
        if prices:
            break
    if not prices:
        raise ValueError("WB price not indexed")
    def correct(price):
        return (price.get("vendorCode") == SKU and price.get("sizes")
                and all(Decimal(str(s.get("price") or 0)) == PRICE
                        and Decimal(str(s.get("discountedPrice") or 0)) == PRICE
                        for s in price["sizes"]))
    if not correct(prices[0]) and apply:
        answer = wb.update_prices([{"nmID": nid, "price": PRICE, "discount": 0}], retries=1)
        note("wb_price_submission", response=answer)
    for delay in (0, 5, 12, 19, 25):
        time.sleep(delay)
        prices = [p for p in wb.get_prices() if p.get("nmID") == nid]
        if len(prices) == 1 and correct(prices[0]):
            note("wb_price_verified", rub=PRICE, nmID=nid)
            return
    raise ValueError("WB price unconfirmed")


def tilda(apply):
    import tilda_commerceml as tc
    from scripts.leoparts_direct_operation_nov21 import site_records
    catalog = site_records()
    if not any(r.get("sku") == "02E927770AL" for r in catalog.values()):
        raise ValueError("Unexpected Tilda catalogue")
    row = lookup(catalog.values(), "sku", "title")
    if not row and apply:
        one = [{"id": SKU, "title": TITLE, "description": DESCRIPTION, "price": PRICE, "qty": 0}]
        imp = tc.build_import_xml(one).replace("<Каталог>", '<Каталог СодержитТолькоИзменения="true">')
        offers = tc.build_offers_xml(one).replace('СодержитТолькоИзменения="false"', 'СодержитТолькоИзменения="true"')
        for payload, parent, element in [(imp, "Каталог", "Товар"), (offers, "ПакетПредложений", "Предложение")]:
            node = ET.fromstring(payload).find(parent)
            if node is None or node.get("СодержитТолькоИзменения") != "true" or [s.findtext("Ид") for s in node.iter(element)] != [SKU]:
                raise ValueError("Unexpected CommerceML scope")
        events = tc.push(os.environ["TILDA_COMMERCEML_URL"], os.environ["TILDA_COMMERCEML_USER"],
                         os.environ["TILDA_COMMERCEML_PASSWORD"], imp, offers)
        note("site_submission", steps=len(events))
    for delay in (0, 5, 10, 20, 25, 35):
        if row:
            break
        time.sleep(delay)
        row = lookup(site_records().values(), "sku", "title")
    if not row:
        raise ValueError("Tilda card not visible yet")
    text = html.unescape(re.sub("<[^>]+>", " ", " ".join(str(row.get(k) or "") for k in ("descr", "text", "description"))))
    detail = {"uid":row["uid"], "sku":row.get("sku"), "title":row.get("title"), "text":text,
              "price":row.get("price"), "quantity":row.get("quantity"), "url":row.get("url")}
    note("site_card", **detail)
    if (row["title"] != TITLE or Decimal(str(row["price"])) != PRICE or str(row.get("quantity")) != "0"
            or DESCRIPTION not in " ".join(text.split())):
        raise ValueError("Tilda contents did not verify")


def wildberries_weight(apply):
    import wb_client as wb
    row = lookup(wb.list_cards(), "vendorCode", "title")
    if not row or row["nmID"] != 2457281023 or row["description"] != DESCRIPTION or row["title"] != TITLE:
        raise ValueError("Unexpected card")
    initial = row["dimensions"]
    if apply and Decimal(str(initial.get("weightBrutto") or 0)) != 8:
        fields = ("nmID", "vendorCode", "title", "description", "brand", "kizMarked", "wholesale",
                  "gtin", "tnved", "documents")
        payload = {k: row[k] for k in fields if k in row}
        payload["characteristics"] = [{"id": ch["id"], "value": ch["value"]} for ch in row["characteristics"]]
        payload["sizes"] = [{k: size[k] for k in ("chrtID", "techSize", "wbSize", "skus") if k in size}
                            for size in row["sizes"]]
        payload["dimensions"] = {k: initial[k] for k in ("width", "height", "length") if initial.get(k)}
        payload["dimensions"]["weightBrutto"] = 8
        ack = wb._request("POST", wb.config.wb_content_base, "/content/v2/cards/update", [payload], retries=1)
        note("wb_weight_submit", response=ack)
        if ack.get("error"):
            raise ValueError("WB rejected weight")
    for delay in (0, 4, 8, 12, 18, 25, 32):
        time.sleep(delay)
        after = lookup(wb.list_cards(), "vendorCode", "title")
        if after and Decimal(str(after.get("dimensions", {}).get("weightBrutto") or 0)) == 8:
            if (after["title"] != TITLE or after["description"] != DESCRIPTION
                    or after["sizes"] != row["sizes"] or after["nmID"] != row["nmID"]):
                raise ValueError("Unexpected card readback")
            note("wb_weight_verified", nmID=after["nmID"], dimensions=after["dimensions"])
            return
        errs = [e for e in wb.get_upload_errors() if SKU in json.dumps(e, ensure_ascii=False)]
        if errs:
            note("wb_weight_errors", errors=errs[:2])
            raise ValueError("WB weight validation failed")
    raise ValueError("Weight not visible yet")

if __name__ == "__main__":
    channel, mode = sys.argv[1:]
    if channel not in {"wb","tilda","wb-weight"} or mode not in {"apply","verify"}:
        raise ValueError("Invalid arguments")
    {"wb":wildberries,"tilda":tilda,"wb-weight":wildberries_weight}[channel](mode == "apply")
