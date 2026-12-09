"""Preview exactly referenced platform images for owner approval.
READ ONLY.  No listing edits; each URL is fetched only once.
"""
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from PIL import Image,ImageOps,ImageDraw,ImageFont
from io import BytesIO
import requests,hashlib,json,math,re,time,os
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"data/plate_media_platform_snapshot_20261209/platform_media_current.json"
OUT=ROOT/"data/plate_media_platform_thumbs_20261209"
OUT.mkdir(parents=True,exist_ok=True)
d=json.loads(SOURCE.read_text())
def is_candidate(r):
    k=str(r.get("sku") or "").casefold()
    if k.startswith("plita-"): return True
    if k in {"0am325066ae","0am3250066ae","0am325025","0am325025m",
             "0cw0am325025","0am325025hc","0am325025h",
             "0am325025x","0am325025ze","0am325025hx","0am325025hxe",
             "0am325025hxf","0am325025hxg","0am325025hxk"}:return True
    return False
def imgurls(platform,r):
    if platform=="ozon":return (r.get("primary") or [])+(r.get("images") or [])
    if platform=="wb":return [z.get("big") for z in r.get("photos") or []]
    if platform=="market":return r.get("pictures") or []
    if platform=="tilda":return [z.get("img") for z in r.get("gallery") or [] if z.get("img")]
    return []
look={}
for platform,source in d["sources"].items():
    if source.get("status")!="complete":continue
    for r in source["items"]:
        if not is_candidate(r):continue
        for slot,u in enumerate(imgurls(platform,r),start=1):
            if not isinstance(u,str) or not u.startswith("http"):continue
            look.setdefault(u,[]).append({"platform":platform,"sku":r.get("sku"),
                      "platform_id":r.get("platform_id"),"slot":slot})
rows=[{"id":f"P{i:04d}","url":url,"usages":uses}
      for i,(url,uses) in enumerate(sorted(look.items()),start=1)]
session=requests.Session()
def fetch(r):
    u=r["url"]
    try:
        a=session.get(u,timeout=17,headers={"User-Agent":"Mozilla/5.0"},stream=True)
        a.raise_for_status()
        data=b""
        for ch in a.iter_content(chunk_size=131072):
            data+=ch
            if len(data)>10000000:raise RuntimeError("Oversized media")
        with Image.open(BytesIO(data)) as im:
            full=ImageOps.exif_transpose(im).convert("RGB")
            width,height=full.size
            thumb=ImageOps.contain(full,(290,184),Image.Resampling.LANCZOS)
            background=Image.new("RGB",(300,194),"#f0f0ef")
            background.paste(thumb,((300-thumb.width)//2,(194-thumb.height)//2))
            background.save(OUT/(r["id"]+".jpg"),quality=80,optimize=True)
            return {"id":r["id"],"status":"ok","sha256":hashlib.sha256(data).hexdigest(),
                    "width":width,"height":height,"bytes":len(data)}
    except Exception as e:
        return {"id":r["id"],"status":"error","error_type":type(e).__name__}
with ThreadPoolExecutor(max_workers=12) as pool:
    futures=[pool.submit(fetch,r) for r in rows]
    results=[f.result() for f in as_completed(futures)]
byid={r["id"]:r for r in results}
def font(size,bold=False):
    p="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(p,size)
for r in rows:r.update(byid[r["id"]])
for pg in range(math.ceil(len(rows)/40)):
    im=Image.new("RGB",(1750,2120),"#14171b")
    draw=ImageDraw.Draw(im)
    for t,r in enumerate(rows[pg*40:(pg+1)*40]):
        x,y=(t%5)*350,(t//5)*265
        thumbfile=OUT/(r["id"]+".jpg")
        if thumbfile.exists():
            thumb=Image.open(thumbfile);im.paste(thumb,(x+25,y+10))
        else:
            draw.rectangle((x+25,y+10,x+325,y+204),fill="#4b1111")
        draw.text((x+18,y+207),r["id"],fill="#ff7d26",font=font(17,True))
        uses=r["usages"]
        lbl=uses[0]["sku"]
        if len(lbl)>24:lbl=lbl[:21]+"..."
        draw.text((x+18,y+231),f"{lbl}  {uses[0]['platform']} #{uses[0]['slot']} ({len(uses)})",
                  fill="#f0f3f5",font=font(12))
    im.save(OUT/f"LIVE_{pg+1:02d}.jpg",quality=85,optimize=True)
(OUT/"index.json").write_text(json.dumps({"checked_at_utc":d["checked_at_utc"],
 "live_platforms":list(d["sources"]),"image_count":len(rows),
 "failed_count":sum(x["status"]!="ok" for x in rows),"images":rows},ensure_ascii=False,indent=2))
print("LIVE_PLATE_CANDIDATE_IMAGES",len(rows),
      "downloaded",sum(x["status"]=="ok" for x in rows),
      "pages",math.ceil(len(rows)/40),flush=True)
