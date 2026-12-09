"""Export SEVEN public media images that differ from local approved sources.
Read-only and byte-for-byte original media, for user/designer review.
"""
from pathlib import Path
from collections import defaultdict
from urllib.parse import urlparse
from datetime import datetime,timezone
from zipfile import ZipFile,ZIP_DEFLATED
from io import BytesIO
from PIL import Image,ImageOps
import json,hashlib,requests
ROOT=Path(__file__).resolve().parents[1]
snap=json.loads((ROOT/"data/plate_media_platform_snapshot_20261209/platform_media_current.json").read_text())
OUT=ROOT/"data/plate_media_platform_extra_20261209";OUT.mkdir(exist_ok=True)
# P IDs from SHA-keyed visually inspected contact sheets 2026-12-09
SELECTED={"P0001","P0009","P0010","P0020","P0057","P0066","P0149"}
def target(r):
    k=str(r.get("sku") or "").casefold()
    return k.startswith("plita-") or k in {"0am325066ae","0am3250066ae","0am325025","0am325025m",
       "0cw0am325025","0am325025hc","0am325025h","0am325025x","0am325025ze",
       "0am325025hx","0am325025hxe","0am325025hxf","0am325025hxg","0am325025hxk"}
def urls(plat,r):
    if plat=="ozon":return (r.get("primary") or [])+(r.get("images") or [])
    if plat=="wb":return [a.get("big") for a in r.get("photos") or []]
    if plat=="market":return r.get("pictures") or []
    if plat=="tilda":return [a.get("img") for a in r.get("gallery") or [] if a.get("img")]
    return []
lookup={}
for platform,x in snap["sources"].items():
    if x.get("status")!="complete":continue
    for r in x["items"]:
        if not target(r):continue
        for slot,u in enumerate(urls(platform,r),1):
            if isinstance(u,str) and u.startswith("http"):
                lookup.setdefault(u,[]).append({"platform":platform,"sku":r.get("sku"),
                    "platform_id":r.get("platform_id"),"slot":slot})
rows=[{"id":"P%04d"%i,"url":u,"usages":v} for i,(u,v) in enumerate(sorted(lookup.items()),1)]
assert len(rows)==157, f"Platform media changed: {len(rows)}"
selected=[r for r in rows if r["id"] in SELECTED]
assert len(selected)==7
entries=[]
with ZipFile(OUT/"platform_only_originals.zip","w",ZIP_DEFLATED,compresslevel=5) as z:
    for r in selected:
        resp=requests.get(r["url"],timeout=25,headers={"User-Agent":"Mozilla/5.0"})
        resp.raise_for_status()
        data=resp.content
        if not 300<len(data)<10000000:raise RuntimeError("Invalid media size "+r["id"])
        with Image.open(BytesIO(data)) as img:
            format=img.format.lower().replace("jpeg","jpg")
            w,h=img.size
        file=r["id"]+"."+format
        z.writestr("ORIGINALS/"+file,data)
        entries.append({**r,"original_file":"ORIGINALS/"+file,"sha256":hashlib.sha256(data).hexdigest(),
                        "width":w,"height":h,"bytes":len(data)})
    z.writestr("index.json",json.dumps({"mode":"READ_ONLY","date":datetime.now(timezone.utc).isoformat(),
           "assets":entries},ensure_ascii=False,indent=2))
print("SEVEN_ORIGINAL_PLATFORM_ONLY_IMAGES",[(x["id"],x["bytes"]) for x in entries],flush=True)
