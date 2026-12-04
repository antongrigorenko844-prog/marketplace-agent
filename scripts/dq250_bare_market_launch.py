"""Create one Market business-catalog offer and check the corresponding Ozon draft inputs."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yandex_market_client as market
import ozon_client as ozon

DATA = ROOT / "drafts/dq250-bare-exchange-20261205"
PRODUCT = json.loads((DATA / "product.json").read_text())
SKU = PRODUCT["sku"]
DONOR = "02E927770AL"
BIZ = 194752944

def mappings(ids):
    code, data = market._request("POST", f"/v2/businesses/{BIZ}/offer-mappings",
                                json_body={"offerIds": ids})
    if code != 200 or data.get("status") != "OK":
        raise RuntimeError(f"Could not read exact Market offers: {code}")
    return {r["offer"]["offerId"]: r for r in data["result"]["offerMappings"]}

def matches(name):
    name = name.lower()
    return any(x in name for x in ("dq250", "dq 250", "dsg6", "dsg 6", "02е", "02e")) and (
        "мехатроник" in name[:14] or "гидроблок" in name[:14] or "гидроплита" in name[:14])

def read_ozon():
    all_rows = ozon.get_product_names()
    if not all_rows:
        raise ValueError("Empty Ozon catalogue")
    relevant = [r for r in all_rows if matches(r.get("name", "")) or r["offer_id"] == SKU]
    return {"mode": "read_only", "catalog_size": len(all_rows),
            "existing_candidates": [[r["offer_id"], r.get("name"), r.get("id")] for r in relevant],
            "pending_fields": ["product photo of assembly without board", "packed weight and dimensions"]}

def run_market():
    if market.get_business_id() != BIZ:
        raise ValueError("Unexpected business")
    active = market.get_all_offers()
    archived = market.get_all_offers(archived=True)
    if not active or not any(r["sku"] == DONOR for r in active + archived):
        raise ValueError("Could not establish active catalog and reference product")
    candidates = [r for r in active + archived if matches(r["name"]) and r["sku"] not in (SKU, DONOR)]
    if candidates:
        return {"state": "review_duplicate", "candidates": candidates}
    entries = mappings([SKU, DONOR])
    if DONOR not in entries or "плат" not in entries[DONOR]["offer"]["name"].lower():
        raise ValueError("Reference item not found")
    mapping = entries[DONOR]["mapping"]
    category = mapping["marketCategoryId"]
    before = entries.get(SKU)
    if before and (before["offer"].get("name"), before["offer"].get("description")) != (PRODUCT["title"], PRODUCT["description"]):
        return {"state": "existing_different", "offerId": SKU}
    result = {"business_id": BIZ, "offer_id": SKU, "price_requested": PRODUCT["prices_rub"]["yandex_market"],
              "checked_active": len(active), "checked_archived": len(archived),
              "reference_category": category, "wrote_stocks": False}
    if not before:
        offer = {"offerId": SKU, "name": PRODUCT["title"], "description": PRODUCT["description"],
                 "marketCategoryId": category, "vendor": PRODUCT["brand"], "basicPrice": {"value": PRODUCT["prices_rub"]["yandex_market"], "currencyId": "RUR"}}
        response = {}
        try:
            code, response = market._request("POST", f"/v2/businesses/{BIZ}/offer-mappings/update",
                                             json_body={"offerMappings": [{"offer": offer}]}, retries=1)
            result["submission"] = {"http": code, "response": response}
        except market.YandexMarketError as exc:
            result["submission"] = {"error": str(exc)[:300]}
        delays = [0, 7, 14, 20] if result.get("submission", {}).get("http", 200) < 400 else [0]
    else:
        delays = [0]
    for delay in delays:
        time.sleep(delay)
        current = mappings([SKU]).get(SKU)
        if current:
            break
    if not current:
        return {**result, "state": "not_in_catalog"}
    row = current["offer"]
    code, data = market._request("POST", f"/v2/businesses/{BIZ}/offer-prices", json_body={"offerIds": [SKU]})
    pr = next((r.get("price") for r in data.get("result", {}).get("offers", []) if r.get("offerId") == SKU), None)
    result.update({"state": "in_catalog", "name": row.get("name"), "description": row.get("description"),
                   "price_readback": pr or row.get("basicPrice"), "pictures_count": len(row.get("pictures") or []),
                   "marketSku": current.get("mapping", {}).get("marketSku")})
    return result

if __name__ == "__main__":
    report = {}
    for key, fn in [("market", run_market), ("ozon", read_ozon)]:
        try:
            report[key] = fn()
        except Exception as exc:
            report[key] = {"state": "error", "reason": str(exc)[:500]}
        print(key, json.dumps(report[key], ensure_ascii=False), flush=True)
    Path("dq250-market-readback.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
