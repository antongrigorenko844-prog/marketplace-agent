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
    if (before.get("name") != PRODUCT["title"] or get_price() != 29500 or
        before.get("description") not in (PRODUCT["original_description"], PRODUCT["description"])):
        raise ValueError("Product identity or terms differ")
    req = {"offerId": SKU, "description": PRODUCT["description"], "condition": PRODUCT["market_condition"]}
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
        if before.get("pictures", []) not in ([], urls):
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
    status = query(f"/v2/campaigns/{CAM}/offers",{"offerIds":[SKU]})
    card = query(f"/v2/businesses/{BIZ}/offer-cards",{"offerIds":[SKU]})
    report = {"requested":req, "verified_price":get_price(), "name":current.get("name"),
              "description":current.get("description"), "actual":{k:current.get(k) for k in req},
              "sales":status, "card":card}
    print("READBACK",json.dumps(report, ensure_ascii=False))
    Path("dq250-market-readback.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
