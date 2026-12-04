"""Read the exact DQ250 exchange card from the seller and public catalogues."""
import os
import sys
from urllib.parse import urljoin

import requests

from dq250_exchange_replace_wb_tilda_cover import (
    SKU, WB_ID, SITE_UID, gallery_state, lookup, note, site_gallery, site_row, source_images,
)


def tilda():
    row = site_row()
    keys = ("uid","sku","title","text","descr","description","price","priceold","quantity",
            "url","disabled","pack_m","pack_x","pack_y","pack_z")
    fields = {k: row.get(k) for k in keys}
    if fields.get("url"):
        fields["url"] = urljoin("https://leoparts-akpp.ru/", fields["url"])
        try:
            response = requests.get(fields["url"], timeout=20)
            fields["public_http"] = response.status_code
            fields["public_url"] = response.url
        except requests.RequestException:
            fields["public_http"] = None
    note("tilda_visible", **fields)
    note("tilda_photos", **gallery_state(site_gallery(row),source_images()))


def wb():
    import wb_client as api
    row = lookup(api.list_cards(), "vendorCode", "title")
    if not row or row["nmID"] != WB_ID or len(row["sizes"]) != 1:
        raise ValueError("Exact WB card not found")
    cid = int(row["sizes"][0]["chrtID"])
    wh = os.environ["WB_WAREHOUSE_ID"]
    stock = api._request("POST", api.config.wb_marketplace_base, "/api/v3/stocks/"+wh, {"chrtIds":[cid]})
    prices = [p for p in api.get_prices() if p.get("nmID")==WB_ID and p.get("vendorCode")==SKU]
    url = f"https://www.wildberries.ru/catalog/{WB_ID}/detail.aspx"
    note("wb_seller", url=url, title=row.get("title"), description=row.get("description"),
         dimensions=row.get("dimensions"), stock=stock.get("stocks"), prices=prices)
    sources = source_images()
    note("wb_photos", **gallery_state([x["big"] for x in row.get("photos") or []],sources))
    for version in ("v4", "v2"):
        try:
            response = requests.get(f"https://card.wb.ru/cards/{version}/detail",
                                    params={"appType":1,"curr":"rub","dest":-1257786,"spp":0,"nm":WB_ID}, timeout=9)
            if response.ok:
                j = response.json()
                products = (j.get("data") or j).get("products") or []
                item = next((x for x in products if x.get("id")==WB_ID),None)
                if item:
                    sizes=[{"available":len(x.get("stocks") or []), "price":x.get("price")} for x in item.get("sizes") or []]
                    note("wb_public", dest="Moscow", id=item["id"], title=item.get("name"), quantity=item.get("totalQuantity"),
                         priceU=item.get("priceU"),salePriceU=item.get("salePriceU"),sizes=sizes)
                    return
            note("wb_public_response", version=version, http=response.status_code)
        except (requests.RequestException, ValueError):
            note("wb_public_unavailable",version=version)
    try:
        rsp=requests.get(url,timeout=10)
        note("wb_product_link",http=rsp.status_code,url=rsp.url)
    except requests.RequestException:
        note("wb_product_link_unavailable")


if __name__=="__main__":
    {"wb":wb,"tilda":tilda}[sys.argv[1]]()
