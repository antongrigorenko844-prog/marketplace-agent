"""Immutable read-only export of three CURRENT Avito registered feed assets.
Do not modify Avito, images, prices or promotion. Save source SHA for future
compare-before-write, including exact active release asset metadata.
"""
from pathlib import Path
from hashlib import sha256
import json,os,sys
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh
OUT=ROOT/"data/plate_media_avito_feeds_20261209";OUT.mkdir(exist_ok=True)
names=("avito_feed.xlsx","avito_dq200_new_20261126.xlsx","avito_tools_feed.xml")
data=gh("GET","/releases/tags/product-photos").json()
index=[]
for name in names:
    asset=b.release_asset(data,name)
    content=b.exact_asset_bytes(asset)
    (OUT/name).write_bytes(content)
    index.append({"name":name,"asset_id":asset["id"],
        "sha256":sha256(content).hexdigest(),"size":len(content),
        "updated_at":asset.get("updated_at")})
(OUT/"avito_feed_sources.json").write_text(
    json.dumps({"mode":"read_only","tag":"product-photos",
                "registered_feeds":index,"feed_writes":0},
               ensure_ascii=False,indent=2))
print("AVITO_CURRENT_THREE_FEEDS_SNAPSHOT",[x["name"] for x in index],flush=True)
