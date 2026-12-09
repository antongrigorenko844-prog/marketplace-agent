"""Exact source originals for hydroplate designer handoff.
No generated automotive parts, no source image transformations.
Preserve each input path plus SHA256 so later uploads cannot be mixed up.
"""
from pathlib import Path
import hashlib,zipfile,json,datetime
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/plate_media_selected_sources_20261209"
OUT.mkdir(parents=True,exist_ok=True)
images=[]
for root in ["photos","photos_avito"]:
    for p in (ROOT/root).rglob("*"):
        if not p.is_file() or p.suffix.lower() not in (".png",".jpg",".jpeg",".webp"):continue
        rel=p.relative_to(ROOT).as_posix()
        if "/_убрано/" in rel:continue
        family=p.relative_to(ROOT).parts[1]
        if root=="photos" and family in {
          "0am325025","0am325025m","0am325066ae","0cw0am325025",
          "Dq200dsg70am0cw"}:
            images.append(("primary",p))
        elif root=="photos" and family.startswith("plita-"):
            images.append(("primary",p))
        elif root=="photos_avito" and family in {
          "0am325025m","0am325066ae","0cw0am325025"}:
            images.append(("primary",p))
        elif root=="photos_avito" and family.startswith("plita-"):
            images.append(("primary",p))
extra=[
 ("primary","social/1/1.jpg"),
 ("review_only","photos/0am325025x/0am325025x_1.png"),
 ("review_only","photos/0AM325587E/0AM325587E_5.png"),
 ("review_only","photos/0AM927769D/0AM927769D_1.png"),
 ("review_only","photos_avito/0am325025j/0am325025j_1.jpg"),
 ("review_only","photos_avito/0am325025j/0am325025j_2.jpg")
]
for category,rel in extra:
    p=ROOT/rel
    if p.exists():images.append((category,p))
for p in (ROOT/"assets/product-intake-v2/bridge/dq200-board-d-20261126").rglob("*"):
    if p.is_file() and p.suffix.lower() in (".png",".jpeg",".jpg"):
        images.append(("review_only",p))
images=sorted({str(p):kind for kind,p in images}.items())
log=[]
outfile=OUT/"selected_source_originals.zip"
with zipfile.ZipFile(outfile,"w",zipfile.ZIP_DEFLATED,compresslevel=5) as z:
    for path,kind in images:
        p=Path(path);raw=p.read_bytes()
        rel=p.relative_to(ROOT).as_posix()
        log.append({"category":kind,"path":rel,
            "sha256":hashlib.sha256(raw).hexdigest(),"size":len(raw)})
        z.write(p,f"{kind}/{rel}")
    z.writestr("original_source_manifest.json",json.dumps({
        "mode":"read_only",
        "note":"Original unchanged existing LEOPARTS product card photos. Do NOT edit original product photos in GitHub.",
        "image_count":len(images),"images":log
    },ensure_ascii=False,indent=2))
print("SELECTED_PLATE_SOURCES",len(images),
      "primary",sum(a["category"]=="primary" for a in log),
      "review",sum(a["category"]=="review_only" for a in log),
      "MB",round(outfile.stat().st_size/1000000,2),flush=True)
