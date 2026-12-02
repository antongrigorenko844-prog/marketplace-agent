"""Change ONLY standalone 0AM927769K price on Tilda LEOPARTS to 38,500 RUB.
Uses the previously verified five-board site-only price pipeline but restricts
targets to EXACTLY the K board. Full public-site non-price and other-price
checksum guards. No marketplace/Avito writes, no stock/media edits.
"""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import site_board_prices as sb

SKU="0AM927769K"
UID="234667588903"
TARGET=38500
REQ=ROOT/"data/site_board_k_38500_request_20261202.json"
OUT=ROOT/"data/site_board_k_38500_result_20261202.json"

def run():
    request=json.loads(REQ.read_text(encoding="utf8"))
    if request.get("site_only") is not True or request.get("mode")!="apply" or request.get("target_skus")!={SKU:TARGET} or request.get("owner_approved") is not True:
        raise ValueError("Exact owner instruction not present")
    # Tilda public storefront is the source of current identity, not guessed
    # from Ozon SKU or another listing.
    recs=sb.site_records()
    matched=[r for r in recs.values() if r.get("sku")==SKU]
    if len(matched)!=1 or str(matched[0].get("uid"))!=UID or str(matched[0].get("externalid",matched[0].get("external_id")))!=SKU:
        raise ValueError("Tilda board K identity/UID mismatch")
    name=str(matched[0].get("title") or "").lower()
    if "0am927769k" not in name or ("плат" not in name and "электрон" not in name):
        raise ValueError("Unexpected title; refuse unrelated listing")
    other_site_prices=json.loads(sb.SITE_PRICES.read_text(encoding="utf8"))
    site_only=json.loads(sb.OVERRIDE.read_text(encoding="utf8"))
    if site_only.get(SKU) not in (39500,TARGET) or other_site_prices.get(SKU.casefold()) not in (39500,TARGET):
        raise ValueError("Unexpected previous website price override")
    # Reuse tested CommerceML payload builder & verification but only for K.
    sb.TARGETS={SKU:TARGET}
    sb.EXPECTED_OLD={SKU:39500}
    sb.REQUEST=REQ
    sb.OUT=OUT
    return sb.main()
if __name__=="__main__":sys.exit(run())
