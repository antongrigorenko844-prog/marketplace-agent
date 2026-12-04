"""Read seller cards and all published prices for comparable LEOPARTS mechatronics."""
import json
import re

from dq250_exchange_wb_tilda import SKU
import wb_client as wb

def emit(**fields):
    print("DQ200_WB " + json.dumps(fields, ensure_ascii=False), flush=True)

def main():
    cards = wb.list_cards()
    prices = {p["nmID"]:p for p in wb.get_prices()}
    emit(catalogue_count=len(cards),priced_cards=len(prices))
    for c in cards:
        title = (c.get("title") or "").casefold()
        sku = str(c.get("vendorCode") or "")
        if not (sku == SKU or sku.casefold().startswith("0am325025h") or
                ("dq200" in title and ("мехатроник" in title and
                   (title.startswith("мехатроник") or "плита" in title or "гидроблок" in title))) or
                (title.startswith(("мехатроник", "гидроблок", "гидравлическ", "плита")) and ("0am" in title or "dsg7" in title))):
            continue
        p = prices.get(c["nmID"]) or {}
        description = " ".join((c.get("description") or "").split())
        if sku.casefold() in ("0am325025h","0am325025x","0am325025ze","dq250-02e-bez-platy"):
            relevant = description[:2600]
        else:
            sentences = re.split(r"(?<=[.!?])\s+|\n+",description)
            relevant = " ".join(s for s in sentences if any(x in s.casefold() for x in ("плат", "соленоид", "гидроблок", "комплект", "обмен")))[:620]
        emit(sku=sku, nmID=c["nmID"],title=c.get("title"),description=relevant,
             set_items=[x.get("value") for x in c.get("characteristics",[]) if str(x.get("name","")).casefold() in ("комплектация","состояние товара")],
             prices=p.get("sizes"),discount=p.get("discount"),clubDiscount=p.get("clubDiscount"))

if __name__=="__main__":
    main()
