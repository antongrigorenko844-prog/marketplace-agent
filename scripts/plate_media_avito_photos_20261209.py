"""Read-only Avito 22 DQ200 plate or mechatronics listings image evidence.
Exact registered release feeds; no Avito seller writes. Original public
photographs remain byte-for-byte unchanged, never AI-generated.
"""
from pathlib import Path
from collections import defaultdict
from io import BytesIO
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor,as_completed
from zipfile import ZipFile,ZIP_DEFLATED
from PIL import Image,ImageOps,ImageDraw,ImageFont
from datetime import datetime,timezone
import json,os,sys,re,requests,hashlib,math
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts.apply_dq200_prices_20261120 import gh
OUT=ROOT/"data/plate_media_avito_photos_20261209"
OUT.mkdir(exist_ok=True)
N="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RE=re.compile(r'https?://[^\s|,;]+')
def rows_xlsx(data,name):
    with ZipFile(BytesIO(data)) as z:
        root=ET.fromstring(z.read("xl/worksheets/sheet2.xml"))
    def text(c):
        if c is None:return ""
        return "".join(e.text or "" for e in c.iter() if e.tag in (N+"t",N+"v"))
    out=[]
    for row in root.findall(".//"+N+"sheetData/"+N+"row"):
        n=int(row.get("r"))
        if n<5:continue
        cells={re.match(r"[A-Z]+",c.get("r")).group():text(c)
               for c in row.findall(N+"c") if c.get("r")}
        adid=cells.get("D") or ""
        if not adid:continue
        out.append({"feed":name,"excel_row":n,"feed_id":adid,
                    "title":cells.get("X") or "",
                    "urls":RE.findall(cells.get("S") or "")})
    return out
def selected(row):
    id=row["feed_id"].casefold()
    if id.startswith("plita-"):return True
    exact={"0am325025-av","0am325025m-av","0am325066ae",
           "0am325025h","0am325025hx","0am325025hxe",
           "0am325025hxf","0am325025hxg","0am325025hxk","0am325025x",
           "leoparts-avito-dq200-cover-20261126-01",
           "leoparts-avito-dq200-no-exchange-34900-20261203-01",
           "leoparts-avito-mechatronics-dq200-all-boards-20261130-01"}
    return id in exact
def collect():
    release=gh("GET","/releases/tags/product-photos").json()
    byname={a["name"]:a for a in release["assets"]}
    rows=[]
    for name in ("avito_feed.xlsx","avito_dq200_new_20261126.xlsx"):
        raw=b.exact_asset_bytes(byname[name])
        rows+=rows_xlsx(raw,name)
    raw=b.exact_asset_bytes(byname["avito_tools_feed.xml"])
    xml=ET.fromstring(raw)
    for el in xml.findall(".//Ad"):
        id=el.findtext("Id") or ""
        rows.append({"feed":"avito_tools_feed.xml","xml_ad_id":id,
            "feed_id":id,"title":el.findtext("Title") or "",
            "urls":[e.get("url") for e in el.findall("Images/Image") if e.get("url")]})
    return byname,[r for r in rows if selected(r)]
assets,rows=collect()
look=defaultdict(list)
for r in rows:
    for slot,url in enumerate(r["urls"],start=1):
        look[url].append({"feed":r["feed"],"feed_id":r["feed_id"],
            "excel_row":r.get("excel_row"),"xml_ad_id":r.get("xml_ad_id"),
            "slot":slot,"title":r["title"]})
imlist=[{"id":"V%04d"%i,"url":url,"usages":uses} for i,(url,uses) in enumerate(sorted(look.items()),start=1)]
def fetch(item):
    url=item["url"]
    try:
        path=urlparse(url).path
        if path.startswith("/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/"):
            filename=path.rsplit("/",1)[-1]
            if filename in assets:
                content=b.exact_asset_bytes(assets[filename])
            else:
                response=requests.get(url,timeout=25);response.raise_for_status();content=response.content
        else:
            response=requests.get(url,timeout=25);response.raise_for_status();content=response.content
        if len(content)>10000000:raise ValueError("Media exceeds 10MB")
        with Image.open(BytesIO(content)) as x:
            rgb=ImageOps.exif_transpose(x).convert("RGB")
            size=list(rgb.size)
            thumb=ImageOps.contain(rgb,(290,184),Image.Resampling.LANCZOS)
            target=Image.new("RGB",(300,194),"#f3f3f0")
            target.paste(thumb,((300-thumb.width)//2,(194-thumb.height)//2))
            target.save(OUT/(item["id"]+".jpg"),quality=82,optimize=True)
        return {"id":item["id"],"status":"ok","sha256":hashlib.sha256(content).hexdigest(),
                "media_ext":"."+str(Image.open(BytesIO(content)).format).lower().replace("jpeg","jpg"),
                "dimensions":size,"bytes":content}
    except Exception as exc:
        return {"id":item["id"],"status":"error","error_type":type(exc).__name__}
with ThreadPoolExecutor(max_workers=7) as pool:
    results=[f.result() for f in as_completed([pool.submit(fetch,r) for r in imlist])]
byid={x["id"]:x for x in results}
def font(s,bold=False):
    p="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(p,s)
for pg in range(math.ceil(len(imlist)/40)):
    board=Image.new("RGB",(1750,2120),"#14171b")
    d=ImageDraw.Draw(board)
    for i,row in enumerate(imlist[pg*40:(pg+1)*40]):
        px,py=(i%5)*350,(i//5)*265
        thumb=OUT/(row["id"]+".jpg")
        if thumb.exists():
            with Image.open(thumb) as img:board.paste(img,(px+25,py+10))
        else:d.rectangle((px+25,py+10,px+325,py+204),fill="#581919")
        d.text((px+18,py+208),row["id"],fill="#ff8127",font=font(17,True))
        usage=row["usages"][0]
        label=usage["feed_id"]
        if len(label)>27: label=label[:24]+"..."
        d.text((px+18,py+230),f"{label} #{usage['slot']} x{len(row['usages'])}",
               fill="#ffffff",font=font(12))
    board.save(OUT/("AVITO_%02d.jpg"%(pg+1)),quality=86,optimize=True)
index=[]
with ZipFile(OUT/"original_photos_avito_review.zip","w",ZIP_DEFLATED,compresslevel=4) as z:
    for row in imlist:
        result=byid[row["id"]]
        ret={k:v for k,v in result.items() if k!="bytes"}
        index.append({**row,**ret})
        if "bytes" in result:
            z.writestr("ORIGINALS/"+row["id"]+ret["media_ext"],result["bytes"])
    z.writestr("exact_active_avito_photo_index.json",json.dumps({
        "checked_utc":datetime.now(timezone.utc).isoformat(),
        "mode":"READ_ONLY","feed_count":3,"selected_listing_count":len(rows),
        "unique_image_urls":len(imlist),"errors":sum(x["status"]!="ok" for x in index),
        "assets":index},ensure_ascii=False,indent=2))
(OUT/"index.json").write_text(json.dumps({"feed_count":3,
   "selected_listing_count":len(rows),
   "unique_image_urls":len(imlist),"errors":sum(x["status"]!="ok" for x in index),
   "assets":index},ensure_ascii=False,indent=2))
print("AVITO_PLATE_PHOTO_EVIDENCE",len(rows),"ads",len(imlist),"unique photo URLs",
      sum(x["status"]=="ok" for x in index),"downloaded",flush=True)
