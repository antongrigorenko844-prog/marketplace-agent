"""Read-only inventory of finished mechatronics across LEOPARTS channels.
Never classify components such as boards, seals, shafts or lids as a finished mechatronic.
Does not publish, upload, or modify any seller records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json
import re
import sys

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "data"
OUT = DATA / "mechatronics_video_inventory_20261208.json"
CATALOG = DATA / "ozon_catalog.xlsx"
EXACT = re.compile(r"(?<![а-яё])мехатроник(?![а-яё])", re.I)
NOT_FINISHED = re.compile(
    r"^(?:крышка|фильтр|болт|плата|прокладка|шток|пыльник|сальник|"
    r"корпус|клапан|соленоид|ремкомплект|поршень|шлейф|пластина|"
    r"клипса|втулка|кольцо|основание|заглушка|уплотнение|гайка|"
    r"электронная плата|блок управления|набор|комплект)\\b", re.I
)


def is_mechatronic(name):
    value = str(name or "").strip()
    return bool(EXACT.search(value) and not NOT_FINISHED.search(value))


def inventory():
    book = load_workbook(CATALOG, read_only=True, data_only=True)
    try:
        sheet = book.active
        result = {}
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            sku, title = str(row[0]).strip(), str(row[1] or "").strip()
            if is_mechatronic(title):
                result[sku] = title
        return result
    finally:
        book.close()


def main():
    result = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "intent": "replace existing ordinary product video, preserve video cover and photographs",
        "writes": 0,
        "catalog": inventory(),
        "channels": {},
    }
    candidates = set(result["catalog"])
    old = DATA / "avito_catalog_listing_index_20261124.json"
    if old.exists():
        groups = json.loads(old.read_text(encoding="utf-8")).get("groups", [])
        for g in groups:
            if is_mechatronic(g.get("name")) and g.get("sku"):
                candidates.add(g["sku"])
    result["potential_skus"] = sorted(candidates)

    try:
        import ozon_client as oz
        cards = oz.get_product_names(sorted(candidates))
        result["channels"]["ozon"] = [
            {"offer_id": c.get("offer_id"), "name": c.get("name"),
             "existing_main_video": any(int(a.get("id") or 0) == 21841
                 for a in c.get("complex_attributes") or [])}
            for c in cards if c.get("offer_id") in candidates
        ]
    except Exception as exc:
        result["channels"]["ozon_error"] = type(exc).__name__ + ": " + str(exc)[:250]

    try:
        import wb_client as wb
        cards = wb.list_cards()
        result["channels"]["wildberries"] = [
            {"offer_id": c.get("vendorCode"), "nmID": c.get("nmID"),
             "name": c.get("title"), "photo_count": len(c.get("photos") or []),
             "existing_main_video": bool(c.get("video"))}
            for c in cards if c.get("vendorCode") in candidates or is_mechatronic(c.get("title"))
        ]
    except Exception as exc:
        result["channels"]["wildberries_error"] = type(exc).__name__ + ": " + str(exc)[:250]

    try:
        import yandex_market_client as ym
        biz = ym.get_business_id()
        found = []
        for start in range(0, len(candidates), 100):
            skus = sorted(candidates)[start:start + 100]
            status, body = ym._request(
                "POST", f"/v2/businesses/{biz}/offer-mappings",
                json_body={"offerIds": skus},
            )
            if status != 200:
                raise RuntimeError(f"Offer read returned {status}: {str(body)[:200]}")
            for item in body.get("result", {}).get("offerMappings", []):
                card = item.get("offer", {})
                if card.get("offerId") in candidates:
                    found.append({
                        "offer_id": card.get("offerId"),
                        "name": card.get("name"),
                        "existing_main_videos": len(card.get("videos") or
                            (card.get("mediaFiles") or {}).get("videos") or []),
                    })
        result["channels"]["yandex_market"] = found
    except Exception as exc:
        result["channels"]["yandex_market_error"] = type(exc).__name__ + ": " + str(exc)[:250]

    try:
        import avito_client as av
        listing = []
        for page in range(1, 51):
            response = av.list_items(page=page, per_page=100)
            ads = response.get("resources") or response.get("items") or []
            if not isinstance(ads, list):
                raise RuntimeError("Avito list items malformed")
            for ad in ads:
                if is_mechatronic(ad.get("title")):
                    listing.append({
                        "avito_id": ad.get("id"), "title": ad.get("title"),
                        "status": ad.get("status"),
                    })
            if len(ads) < 100:
                break
        result["channels"]["avito"] = listing
    except Exception as exc:
        result["channels"]["avito_error"] = type(exc).__name__ + ": " + str(exc)[:250]

    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"writes": 0, "potential_skus": len(candidates),
        "platform_counts": {k: len(v) for k, v in result["channels"].items() if isinstance(v, list)},
        "errors": {k: v for k, v in result["channels"].items() if k.endswith("_error")}},
        ensure_ascii=False))


if __name__ == "__main__":
    main()
