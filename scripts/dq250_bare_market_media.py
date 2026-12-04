"""Attach owner-confirmed media and supplied attributes to this one Market offer."""
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yandex_market_client as ym

DATA = ROOT / "drafts/dq250-bare-exchange-20261205"
PRODUCT = json.loads((DATA / "product.json").read_text())
SKU = PRODUCT["sku"]
BIZ = 194752944
CAM = 141377963

def query(endpoint, body):
    code, data = ym._request("POST", endpoint, json_body=body)
    if code != 200 or data.get("status") != "OK" or data.get("errors"):
        raise ValueError(f"Market read failed: HTTP {code}")
    return data["result"]

def offer():
    rows = query(f"/v2/businesses/{BIZ}/offer-mappings", {"offerIds": [SKU]})["offerMappings"]
    if len(rows) != 1 or rows[0]["offer"]["offerId"] != SKU:
        raise ValueError("Expected single existing product")
    return rows[0]["offer"]

def get_price():
    rows = query(f"/v2/businesses/{BIZ}/offer-prices", {"offerIds": [SKU]})["offers"]
    if len(rows) != 1 or rows[0].get("offerId") != SKU:
        raise ValueError("Missing independent price readback")
    return rows[0]["price"]["value"]

def main():
    if SKU != "dq250-02e-bez-platy" or ym.get_business_id() != BIZ:
        raise ValueError("Out of scope")
    before = offer()
    if (before.get("name") not in (PRODUCT["original_title"], PRODUCT["title"]) or get_price() != PRODUCT["prices_rub"]["yandex_market"] or
        before.get("description") not in (PRODUCT["original_description"], PRODUCT["description"])):
        raise ValueError("Product identity or terms differ")
    req = {"offerId": SKU, "name": PRODUCT["title"], "description": PRODUCT["description"], "condition": PRODUCT["market_condition"]}
    media = PRODUCT["photos"]
    for item in media:
        url = item["url"]
        if urlparse(url).scheme != "https":
            raise ValueError("Non-HTTPS image URL")
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != item["sha256"]:
            raise ValueError("Image checksum differs")
    if media:
        urls = [item["url"] for item in media]
        if before.get("pictures", []) != urls[:len(before.get("pictures", []))]:
            raise ValueError("Unexpected image gallery; refusing to replace")
        req["pictures"] = urls
    if PRODUCT.get("brand"):
        req["vendor"] = PRODUCT["brand"]
    if PRODUCT.get("packed_dimensions_cm"):
        dims = PRODUCT["packed_dimensions_cm"]
        if not all(isinstance(dims.get(k), (int, float)) and dims[k] > 0 for k in ("length","width","height")):
            raise ValueError("Invalid owner dimensions")
        req["weightDimensions"] = {**dims, "weight": PRODUCT["packed_weight_g"]/1000}
    if len(req) > 1 and any(before.get(k) != v for k,v in req.items()):
        code, data = ym._request("POST", f"/v2/businesses/{BIZ}/offer-mappings/update",
                                 json_body={"offerMappings":[{"offer":req}]}, retries=1)
        print("Submission:", code, json.dumps(data, ensure_ascii=False)[:700])
    for delay in (1, 7, 12, 20):
        time.sleep(delay)
        current = offer()
        if all(current.get(k) == v for k,v in req.items()):
            break
    all_stocks = query(f"/v2/campaigns/{CAM}/offers/stocks", {"offerIds": [SKU]})["warehouses"]
    if PRODUCT.get("set_fbs_quantity") is not None:
        if (current.get("description") != PRODUCT["description"] or
            get_price() != PRODUCT["prices_rub"]["yandex_market"] or current.get("condition", {}).get("type") != "RENOVATED"):
            raise ValueError("Price, exchange or condition not yet confirmed")
        if str(ym._creds()[1]) != str(CAM):
            raise ValueError("Wrong campaign")
        controls = query(f"/v2/campaigns/{CAM}/offers/stocks", {"offerIds":["02E927770AL","0am325025H","Dq500","0AM325587E"]})["warehouses"]
        known = {row["warehouseId"] for row in controls}
        if len(known) != 1 or any(row["warehouseId"] not in known for row in all_stocks):
            raise ValueError("Expected single seller warehouse")
        def fit_count(rows):
            return sum(i["count"] for wh in rows for off in wh.get("offers", [])
                       if off.get("offerId") == SKU for i in off.get("stocks", [])
                       if i.get("type") == "FIT")
        quantity = PRODUCT["set_fbs_quantity"]
        if fit_count(all_stocks) != quantity:
            if fit_count(all_stocks) != 0:
                raise ValueError("Stock changed concurrently")
            updated, errors = ym.update_stocks({SKU:quantity}, single_attempt=True)
            print("Stock response:", updated, errors)
            for delay in (2, 5, 8, 15):
                time.sleep(delay)
                all_stocks = query(f"/v2/campaigns/{CAM}/offers/stocks", {"offerIds": [SKU]})["warehouses"]
                if fit_count(all_stocks) == quantity:
                    break
    status = query(f"/v2/campaigns/{CAM}/offers",{"offerIds":[SKU]})
    card = query(f"/v2/businesses/{BIZ}/offer-cards",{"offerIds":[SKU]})
    report = {"requested":req, "verified_price":get_price(), "name":current.get("name"),
              "description":current.get("description"), "actual":{k:current.get(k) for k in req},
              "sales":status, "card":card, "warehouse_stock":all_stocks}
    print("READBACK",json.dumps(report, ensure_ascii=False))
    Path("dq250-market-readback.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
