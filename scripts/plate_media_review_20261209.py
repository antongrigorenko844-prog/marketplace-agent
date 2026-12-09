"""LEOPARTS all repo images low-resolution review index, READ ONLY.
Keeps every photograph uncropped. Does not alter source files or marketplaces.
"""
from pathlib import Path
from PIL import Image,ImageOps,ImageDraw,ImageFont
import json,hashlib,math
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/plate_media_review_20261209"
OUT.mkdir(parents=True,exist_ok=True)
exts={".png",".jpg",".jpeg",".webp",".gif",".bmp",".tif",".tiff"}
roots=["photos","photos_avito","assets","social","drafts","data/outbox","data/market_media_preview_20261126","data/market_recovery_media"]
files=sorted(set(p for r in roots if (ROOT/r).exists() for p in (ROOT/r).rglob("*")
  if p.is_file() and p.suffix.lower() in exts and "/fonts/" not in p.as_posix()))
def font(size,bold=False):
    p="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(p,size)
rows=[];thumbs=[]
for i,p in enumerate(files,1):
    rel=str(p.relative_to(ROOT))
    tag=f"A{i:04d}"
    try:
        raw=p.read_bytes();sha=hashlib.sha256(raw).hexdigest()
        with Image.open(p) as img:
            im=ImageOps.exif_transpose(img).convert("RGB")
            wh=list(im.size)
            preview=ImageOps.contain(im,(290,184),Image.Resampling.LANCZOS)
            thumb=Image.new("RGB",(300,194),"#f0f0ee")
            thumb.paste(preview,((300-preview.width)//2,(194-preview.height)//2))
            thumb.save(OUT/f"{tag}.jpg",quality=78,optimize=True)
            thumbs.append((tag,rel,thumb))
            rows.append({"id":tag,"path":rel,"sha256":sha,"size_bytes":len(raw),"dimensions":wh,"status":"ok"})
    except Exception as exc:
        rows.append({"id":tag,"path":rel,"status":"unreadable","error_type":type(exc).__name__})
for pg in range(math.ceil(len(thumbs)/40)):
    subset=thumbs[pg*40:(pg+1)*40];W,H=5*350,8*265
    sheet=Image.new("RGB",(W,H),"#14171b")
    d=ImageDraw.Draw(sheet)
    for i,(tag,rel,img) in enumerate(subset):
        x,y=(i%5)*350,(i//5)*265
        sheet.paste(img,(x+25,y+10))
        d.text((x+20,y+209),tag,fill="#ff761a",font=font(16,True))
        leaf=rel if len(rel)<=44 else rel[:17]+"…"+rel[-24:]
        d.text((x+20,y+230),leaf,fill="#f3f6f8",font=font(10))
    sheet.save(OUT/f"INDEX_{pg+1:02d}.jpg",quality=85,optimize=True)
(OUT/"index.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2))
print("REPO_MEDIA_CONTACT_SHEETS",len(files),"pages",math.ceil(len(thumbs)/40),
      "distinct_sha256",len({r.get("sha256") for r in rows if r.get("sha256")}),flush=True)
