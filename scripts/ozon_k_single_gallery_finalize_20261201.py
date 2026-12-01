"""Finalize Ozon K gallery: exact single image, readback guarded against human drift."""
import base64,hashlib,io,json,os,sys,time
from datetime import datetime,timezone
from pathlib import Path
import requests
from PIL import Image,ImageChops,ImageStat
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));os.chdir(ROOT)
import ozon_client as oz
OFFER="0AM927769K";SKU="6344654802"
FIRST=ROOT/"data/ozon_k_user_single_cover_20261201_result.json"
OUT=ROOT/"data/ozon_k_single_gallery_finalize_20261201_result.json"
PAY=ROOT/"data/ozon_k_user_graphic_20261201.jpg.b64"
HASH="91cc5e4fdb2fcf852d844ae85aadb32fd4a05347520316e55f8ba5dfddb14ace"
def now():return datetime.now(timezone.utc).isoformat()
def save(r):OUT.write_text(json.dumps(r,ensure_ascii=False,indent=2)+"\n");print(json.dumps(r,ensure_ascii=False),flush=True)
def one(rows):
    a=[x for x in rows if x.get("offer_id")==OFFER]
    if len(a)!=1:raise ValueError("Wrong Ozon offer readback "+str(len(a)))
    p=a[0]
    if str(p.get("sku"))!=SKU:raise ValueError("Ozon SKU identity drift")
    return p
def live():return one(oz.get_product_info_list([OFFER]))
def gal(p):
    v=p.get("primary_image") or ""
    if isinstance(v,list):v=v[0] if v else ""
    return list(dict.fromkeys(([v] if v else [])+[x for x in p.get("images",[]) if x]))
def pics(p):
    d=oz._post("/v2/product/pictures/info",{"product_id":[str(p["id"])]},retries=1)
    rows=[x for x in d.get("items",[]) if str(x.get("product_id"))==str(p["id"])]
    if len(rows)!=1:raise ValueError("Bad picture info")
    return rows[0]
def mae(url,b):
    rr=requests.get(url,timeout=40);rr.raise_for_status()
    with Image.open(io.BytesIO(rr.content)) as im:a=im.convert("RGB").resize((240,240))
    with Image.open(io.BytesIO(b)) as im:c=im.convert("RGB").resize((240,240))
    return round(sum(ImageStat.Stat(ImageChops.difference(a,c)).mean)/3,2)
def main():
    if os.getenv("GITHUB_REF")!="refs/heads/main":raise ValueError("main only")
    r={"offer_id":OFFER,"sku":SKU,"status":"preflight","started":now(),"other_sku_writes":0,"stock_writes":0,"price_writes":0,"submitted":False}
    save(r)
    try:
        prior=json.loads(FIRST.read_text())
        if prior.get("offer_id")!=OFFER or str(prior.get("sku"))!=SKU or not prior.get("ozon_submit"):
            raise ValueError("Previous request receipt mismatch")
        b=base64.b64decode(PAY.read_text().strip(),validate=True)
        if hashlib.sha256(b).hexdigest()!=HASH:raise ValueError("Approved picture digest mismatch")
        url=prior.get("approved_url")
        if not url or "/0AM927769K-owner-graphic-only-20261201.jpg?" not in url:
            raise ValueError("Unexpected approved image URL")
        p=live();before=gal(p);pp=pics(p)
        if pp.get("color_photo") or pp.get("photo_360"):raise ValueError("Other media exist; stop")
        expected=prior.get("after_gallery")
        if before!=expected:raise ValueError("Gallery changed since last report; do not overwrite")
        delta=mae(before[0],b) if before else 999
        if delta>=23:raise ValueError("New primary picture not verified as owner graphic; MAE "+str(delta))
        r.update(product_id=p["id"],before_gallery=before,old_task_id=prior.get("ozon_response",{}).get("task_id"),new_primary_mae=delta)
        save(r)
        if len(before)==1:
            r.update(status="verified_already_single",after_gallery=before,verified_at=now());save(r);return
        # v2: Omit primary_image entirely, supply the entire final gallery of one item.
        data={"items":[{"offer_id":OFFER,"images":[url]}]}
        r.update(status="submitting",submitted_payload=data);save(r)
        ack=oz._post("/v2/product/pictures/import",data,retries=1)
        if not ack or ack.get("error"):raise ValueError("Ozon rejected "+str(ack)[:400])
        r.update(submitted=True,task=ack.get("task_id"),status="submitted_pending_readback")
        save(r)
        for n in range(1,32):
            time.sleep(8)
            a=live();g=gal(a);pi=pics(a)
            g2=list(dict.fromkeys((pi.get("primary_photo") or [])+(pi.get("photo") or [])))
            r.update(checks=n,after_gallery=g,picture_info_after=g2,last_check=now())
            if len(g)==1 and len(g2)==1:
                err=mae(g[0],b)
                r["mae"]=err
                if err<23:
                    r.update(status="verified",verified_at=now());save(r);return
            if n%5==0:save(r)
        r["status"]="submitted_pending_readback";save(r)
    except Exception as e:
        r.update(status="blocked_or_uncertain",error=str(e)[:600],error_at=now());save(r);raise
if __name__=="__main__":main()
