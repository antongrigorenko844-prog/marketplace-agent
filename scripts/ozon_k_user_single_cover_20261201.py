"""Replace ONLY Ozon board K gallery with the owner-approved graphic, 2026-12-01."""
import base64
import hashlib
import io
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageStat

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.chdir(ROOT)
import ozon_client as oz
from photo_host import upload_file

OFFER="0AM927769K"
OZON_SKU="6344654802"
INPUT=ROOT/"data/ozon_k_user_graphic_20261201.jpg.b64"
TARGET=ROOT/"reports/ozon_k_user_graphic_20261201.jpg"
REPORT=ROOT/"data/ozon_k_user_single_cover_20261201_result.json"
EXPECTED_SHA="91cc5e4fdb2fcf852d844ae85aadb32fd4a05347520316e55f8ba5dfddb14ace"
ASSET="0AM927769K-owner-graphic-only-20261201.jpg"

def now():
    return datetime.now(timezone.utc).isoformat()

def save(record):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(record,ensure_ascii=False,default=str),flush=True)

def only(rows,where):
    matches=[x for x in rows if where(x)]
    if len(matches)!=1:
        raise RuntimeError("Exact Ozon identity not unique: "+str(len(matches)))
    return matches[0]

def read_exact():
    info=only(oz.get_product_info_list([OFFER]),lambda x:x.get("offer_id")==OFFER)
    if str(info.get("sku"))!=OZON_SKU:
        raise RuntimeError("STOP: Ozon SKU changed: "+str(info.get("sku")))
    if not info.get("id"):
        raise RuntimeError("STOP: missing product ID")
    return info

def gallery(p):
    primary=p.get("primary_image") or ""
    if isinstance(primary,list):
        primary=primary[0] if primary else ""
    extra=p.get("images") or []
    return list(dict.fromkeys(([primary] if primary else [])+[x for x in extra if x]))

def picture_details(product_id):
    data=oz._post("/v2/product/pictures/info",{"product_id":[str(product_id)]},retries=1)
    return only(data.get("items",[]),lambda x:str(x.get("product_id"))==str(product_id))

def sim(url,expected):
    res=requests.get(url,timeout=40)
    res.raise_for_status()
    with Image.open(io.BytesIO(res.content)) as im:
        target=im.convert("RGB").resize((240,240),Image.Resampling.LANCZOS)
    with Image.open(io.BytesIO(expected)) as im:
        expected_img=im.convert("RGB").resize((240,240),Image.Resampling.LANCZOS)
    mae=sum(ImageStat.Stat(ImageChops.difference(target,expected_img)).mean)/3
    return round(mae,2)

def main():
    if os.environ.get("GITHUB_REF")!="refs/heads/main":
        raise RuntimeError("Only main branch may update live Ozon")
    r={"offer_id":OFFER,"sku":OZON_SKU,"status":"started","started_utc":now(),
       "price_writes":0,"stock_writes":0,"other_sku_writes":0,
       "image_upload":"not_started","ozon_submit":False}
    save(r)
    try:
        # Verify actual approved JPG bytes, not the UTF-8 staging file.
        b64=INPUT.read_text(encoding="ascii").strip()
        raw=base64.b64decode(b64,validate=True)
        digest=hashlib.sha256(raw).hexdigest()
        if digest!=EXPECTED_SHA:
            raise RuntimeError("STOP: image digest mismatch: "+digest)
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            if im.format!="JPEG" or im.size!=(1254,1254):
                raise RuntimeError("STOP: unexpected image format/dimensions")
        TARGET.parent.mkdir(parents=True,exist_ok=True)
        TARGET.write_bytes(raw)
        initial=read_exact()
        product_id=initial["id"]
        before=gallery(initial)
        pic=picture_details(product_id)
        if pic.get("photo_360"):
            raise RuntimeError("STOP: 360 media exists; manual review required")
        color=pic.get("color_photo") or []
        if color:
            raise RuntimeError("STOP: color photo exists; manual review required")
        r.update(product_id=str(product_id),before_gallery=before,before_picture_info=pic,
                 new_image_sha256=digest,new_image_size=len(raw),status="preflight_verified")
        save(r)
        url=upload_file(str(TARGET),filename=ASSET)
        check=requests.get(url,timeout=40)
        check.raise_for_status()
        if hashlib.sha256(check.content).hexdigest()!=digest:
            raise RuntimeError("STOP: Github Release asset digest mismatch")
        r.update(approved_url=url,image_upload="verified")
        save(r)
        if len(before)==1:
            try:
                before_error=sim(before[0],raw)
            except Exception:
                before_error=None
            if before_error is not None and before_error<12:
                r.update(status="verified_already_single_photo",after_gallery=before,mean_error=before_error,verified_utc=now())
                save(r)
                return
        # v2 pictures import accepts a primary image and an empty additional gallery.
        # This operation does not write any product attributes, price or stock.
        payload={"items":[{"offer_id":OFFER,"primary_image":url,"images":[]}]}
        r.update(status="submitting",submitted_payload=payload)
        save(r)
        answer=oz._post("/v2/product/pictures/import",payload,retries=1)
        if not answer or answer.get("error"):
            raise RuntimeError("Ozon photo import rejected: "+str(answer)[:400])
        r.update(ozon_submit=True,ozon_response=answer,status="submitted_pending_readback")
        save(r)
        for attempt in range(1,21):
            time.sleep(8)
            item=read_exact()
            g=gallery(item)
            pi=picture_details(product_id)
            g2=list(dict.fromkeys((pi.get("primary_photo") or [])+(pi.get("photo") or [])))
            r.update(last_check=now(),checks=attempt,after_gallery=g,pictures_info_after=g2)
            if len(g)==1 and len(g2)==1:
                try:
                    err=sim(g[0],raw)
                    r["mean_pixel_error"]=err
                except Exception as e:
                    r["pixel_check_error"]=str(e)[:220]
                    err=None
                if err is not None and err<23:
                    r.update(status="verified",verified_utc=now())
                    save(r)
                    return
                if err is not None and err>=23:
                    r["status"]="one_image_but_different_pixels"
                    save(r)
                    continue
            if attempt%4==0:
                save(r)
        r["status"]="submitted_pending_readback"
        save(r)
    except Exception as e:
        r.update(status="blocked_or_uncertain",error=str(e)[:700],error_utc=now())
        save(r)
        raise

if __name__=="__main__":
    main()
