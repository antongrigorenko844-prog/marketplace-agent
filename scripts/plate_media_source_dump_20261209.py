"""Export current LEOPARTS-owned source graphics for OFFLINE assessment.
Read-only: no seller API calls, no media replacements, no listing writes.
Output is a portable source evidence ZIP, not a finished designer package.
"""
from pathlib import Path
from collections import Counter
import hashlib,json,shutil,zipfile
root=Path(__file__).resolve().parents[1]
out=root/"data/plate_media_source_dump_20261209"
out.mkdir(parents=True,exist_ok=True)
roots=("photos","photos_avito","assets","social","drafts")
exts={".png",".jpg",".jpeg",".webp",".gif",".bmp",".tif",".tiff",".svg"}
files=[]
for r in roots:
    base=root/r
    if not base.exists():continue
    for p in base.rglob("*"):
        if p.is_file() and p.suffix.lower() in exts and "/fonts/" not in p.as_posix():
            files.append(p)
# Secondary graphics in known data folders; no old backups, no large videos.
for folder in ("data/outbox","data/market_media_preview_20261126","data/market_recovery_media"):
    base=root/folder
    if base.exists():
        files.extend(p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in exts)
meta=[
 "data/content_manifest.json",
 "data/avito_designer_galleries_20261205.json",
 "data/avito_catalog_listing_index_20261124.json",
 "data/avito_links.json",
 "data/avito_live.json",
 "data/market_recovery_media/inventory.json",
 "data/market_media_preview_20261126/review.json",
 "data/ozon_profit_first_20261127/live/product_info.json",
 "data/tilda_images_sent.json",
 "data/market_recovery_media/sheet_01.json",
 "data/market_recovery_media/sheet_02.json",
 "data/market_recovery_media/video_inventory.json",
 "data/avito_delivery_readback_20261208.json",
 "data/avito_designer_galleries_20261205_result.json",
 "data/avito_boards_media_expected_20261127.json",
 "data/avito_boards_media_sources_20261127.json",
 "data/avito_boards_original_photos_20261127_expected.json",
 "data/avito_boards_original_photos_20261127_sources.json",
 "data/market_products.json",
 "data/ozon_catalog.xlsx",
 "data/avito_feed.xlsx",
 "data/master_control.xlsx",
 "data/avito_dq200_new_20261126.xlsx",
 "data/market_catalog.xlsx",
 "data/wb_catalog.xlsx",
]
imgs=sorted(set(files))
index=[]
outzip=out/"raw_source_bundle.zip"
with zipfile.ZipFile(outzip,"w",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
    for p in imgs:
        rel=p.relative_to(root).as_posix()
        b=p.read_bytes()
        sha=hashlib.sha256(b).hexdigest()
        index.append({"path":rel,"sha256":sha,"bytes":len(b),"ext":p.suffix.lower()})
        z.write(p,"source/"+rel)
    for q in meta:
        p=root/q
        if p.is_file() and p.stat().st_size<6500000:
            z.write(p,"metadata/"+q)
    z.writestr("source_index.json",json.dumps({
       "repository":"antongrigorenko844-prog/marketplace-agent",
       "source_commit":__import__("subprocess").check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip(),
       "image_count":len(index),"images":index,
       "note":"Read-only repository image archive for plate review. NOT an exact live state of marketplaces."
    },ensure_ascii=False,indent=2))
print("PLATE_RAW_EVIDENCE_ARCHIVE_READY",len(imgs),len({r["sha256"] for r in index}),
      outzip.stat().st_size,"bytes",flush=True)
