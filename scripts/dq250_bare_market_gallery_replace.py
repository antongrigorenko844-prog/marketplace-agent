"""Replace only the second image of the DQ250 exchange product in the business catalogue."""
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

PRODUCT = json.loads((ROOT / "drafts/dq250-bare-exchange-20261205/product.json").read_text())
SKU = "dq250-02e-bez-platy"
BIZ = 194752944

def read():
    c, data = ym._request("POST", f"/v2/businesses/{BIZ}/offer-mappings", json_body={"offerIds":[SKU]})
    if c != 200 or data.get("status") != "OK" or data.get("errors"):
        raise RuntimeError(f"Market query failed: HTTP {c}")
    rows = data["result"]["offerMappings"]
    if len(rows) != 1 or rows[0]["offer"].get("offerId") != SKU:
        raise RuntimeError("Missing unique SKU")
    return rows[0]["offer"]

def fields(row):
    return {k:row.get(k) for k in ("name","description","basicPrice","vendor","condition","weightDimensions","video")}

def main():
    if ym.get_business_id() != BIZ or PRODUCT.get("sku") != SKU:
        raise ValueError("Wrong business or SKU")
    expected_gallery = PRODUCT["photos"]
    urls = [p["url"] for p in expected_gallery]
    prior = PRODUCT["replace_gallery"]
    if len(urls) != 2 or len(prior) != 2 or urls[0] != prior[0] or urls[1] == prior[1]:
        raise ValueError("Change must affect only the second image")
    for item in expected_gallery:
        if urlparse(item["url"]).scheme != "https":
            raise ValueError("Expected HTTPS")
        asset = requests.get(item["url"], timeout=30)
        asset.raise_for_status()
        if hashlib.sha256(asset.content).hexdigest() != item["sha256"]:
            raise ValueError("New image checksum mismatch")
    before = read()
    current = before.get("pictures") or []
    if current not in (prior,urls):
        raise ValueError("Different gallery found on seller account")
    protected = fields(before)
    if current == prior:
        c, data = ym._request("POST", f"/v2/businesses/{BIZ}/offer-mappings/update",
                             json_body={"offerMappings":[{"offer":{"offerId":SKU,"pictures":urls}}]},retries=1)
        print("SUBMIT",c,json.dumps(data,ensure_ascii=False)[:600],flush=True)
    for wait in (1,7,12,20,30):
        time.sleep(wait)
        current = read()
        if current.get("pictures") == urls:
            break
    receipt = {"offer_id":SKU, "market_gallery":current.get("pictures"),"new_graphic_sha256":expected_gallery[1]["sha256"],
               "primary_unchanged":current.get("pictures",[])[0:1]==prior[0:1],"fields_match":protected==fields(current)}
    receipt["verified"] = receipt["market_gallery"] == urls and receipt["fields_match"] and receipt["primary_unchanged"]
    Path("dq250-market-readback.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
    print("READBACK",json.dumps(receipt,ensure_ascii=False),flush=True)
    if not receipt["verified"]:
        raise ValueError("Media update still unverified")

if __name__=="__main__":
    main()
