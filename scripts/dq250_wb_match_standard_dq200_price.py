"""Align only the DQ250 exchange price to the matched board-free standard DQ200."""
import sys
import time
from decimal import Decimal

from dq250_exchange_wb_tilda import SKU, note
import wb_client as wb

TARGET = 2457281023
REFERENCE = 681503332
BASE = 72474
DISCOUNT = 5
EFFECTIVE = Decimal("68850.30")


def price_snapshot():
    ids = {REFERENCE: "0am325025H", TARGET: SKU}
    rows = {}
    for p in wb.get_prices():
        n = p["nmID"]
        if n not in ids:
            continue
        if n in rows or p.get("vendorCode") != ids[n] or len(p.get("sizes", [])) != 1 or p.get("currencyIsoCode4217") != "RUB":
            raise ValueError("Unexpected size, currency, or target identity")
        size = p["sizes"][0]
        rows[n] = (Decimal(str(size["price"])), p["discount"], Decimal(str(size["discountedPrice"])),
                   p.get("clubDiscount"), Decimal(str(size["clubDiscountedPrice"])))
    if set(rows) != set(ids):
        raise ValueError("Missing exact products")
    return rows


def main(mode):
    required = (Decimal(BASE), DISCOUNT, EFFECTIVE, 0, EFFECTIVE)
    before = price_snapshot()
    if before[REFERENCE] != required:
        raise ValueError("DQ200 reference price changed; new comparison required")
    note("before", reference=[str(x) for x in before[REFERENCE]], target=[str(x) for x in before[TARGET]])
    if before[TARGET] == required:
        note("verified", nmID=TARGET, base=BASE, discount=DISCOUNT, effective=str(EFFECTIVE))
        return
    if before[TARGET] != (Decimal(29500),0,Decimal(29500),0,Decimal(29500)):
        raise ValueError("Unexpected pre-existing price; preserve concurrent seller changes")
    if mode == "apply":
        result = wb.update_prices([{"nmID":TARGET, "price":BASE, "discount":DISCOUNT}], retries=1)
        note("submitted", response=result)
        if result.get("error"):
            raise ValueError("WB rejected the price update")
    for delay in (3,5,8,14,24,35,50,60,60):
        time.sleep(delay)
        after = price_snapshot()
        if after[REFERENCE] != required:
            raise ValueError("Reference changed during verification")
        if after[TARGET] == required:
            note("verified",nmID=TARGET,reference_nmID=REFERENCE,base=BASE,discount=DISCOUNT,effective=str(EFFECTIVE))
            return
    if mode == "apply" and (result.get("data") or {}).get("id"):
        note("task_status",result=wb.get_price_upload_result(result["data"]["id"]))
    raise ValueError("Updated seller price has not been verified")


if __name__=="__main__":
    mode = sys.argv[1]
    if mode not in ("apply","verify"):
        raise ValueError("Unknown mode")
    main(mode)
