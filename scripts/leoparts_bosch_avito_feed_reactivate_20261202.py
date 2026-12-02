"""Surgical Avito feed restoration for Bosch DQ200 existing autoload ID.
Reads latest public published feed as base. Adds ONE row only, retains all
other rows/cells/prices. Publishes stable release asset and verifies bytes.
No new Avito ID and no direct account stock writes.
"""
import os,sys,json,hashlib,datetime,time,io
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import requests
from openpyxl import load_workbook
import avito_feed
from photo_host import upload_file
from avito_stock_client import StockClient
SKU="0am325025x"
AVITO_ID=8252041186
BASE="https://github.com/antongrigorenko844-prog/marketplace-agent/releases/download/product-photos/avito_feed.xlsx"
OUT=ROOT/"data/leoparts_bosch_avito_feed_reactivate_20261202.json"
REPORT={"sku":SKU,"avito_listing_id":AVITO_ID,"status":"started","physical_stock":5,
        "other_sku_writes":0,"price_writes_other_skus":0,"seller_api_writes":0,"feed_row_changes":0,
        "checked_utc":datetime.datetime.now(datetime.timezone.utc).isoformat()}
def save():
    OUT.write_text(json.dumps(REPORT,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
    print("AVITO_BOSCH_REACTIVATE",json.dumps(REPORT,ensure_ascii=False)[:5200],flush=True)
def rows(ws):
    d={}
    for i,row in enumerate(ws.iter_rows(min_row=5,values_only=True),start=5):
        if len(row)<34 or not row[3]:continue
        k=str(row[3]).strip()
        if k in d:raise RuntimeError("Duplicate Avito feed ID "+k)
        d[k]=(i,row)
    return d
def filehash(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def one_qty(path,col):
    w=load_workbook(path,read_only=True,data_only=True)
    try:
        sh=w['Товары'] if 'Товары' in w.sheetnames and 'master_control' in str(path) else w.active
        rr=[r for r in sh.iter_rows(min_row=2,values_only=True) if str(r[0] or '').strip()==SKU]
        if len(rr)!=1 or rr[0][col-1]!=5:raise RuntimeError("Physical stock source changed")
    finally:w.close()
def main():
    save()
    try:
        one_qty(ROOT/'data/ozon_catalog.xlsx',8);one_qty(ROOT/'data/master_control.xlsx',10)
        # Existing autoload identity: 'old' is the known removed-from-feed state.
        cl=StockClient()
        if cl.link_issues().get(SKU):raise RuntimeError("Autoload identity mapping changed")
        native=cl._request("GET",f"/core/v1/accounts/{cl._account}/items/{AVITO_ID}/")
        if native.get('autoload_item_id')!=SKU or native.get('status') not in ('old','active'):
            raise RuntimeError("Avito old listing no longer associated with exact SKU")
        REPORT['native_before_status']=native.get('status')
        address=os.getenv('AVITO_SELLER_ADDRESS') or ''
        if not address:raise RuntimeError("Seller address unavailable")
        cand="/tmp/leoparts_bosch_avito_candidate_20261202.xlsx"
        stats=avito_feed.build_avito_feed(str(ROOT/'data/ozon_catalog.xlsx'),str(ROOT/'data/avito_template.xlsx'),cand,address)
        nw=load_workbook(cand,read_only=True,data_only=True)
        try:
            m=rows(nw['Объявления'])
            if SKU not in m or SKU+'-av' in m:raise RuntimeError('Target candidate identity unexpected')
            ri,row=m[SKU]
            if row[8] not in (None,''):raise RuntimeError('Unexpected AvitoId for existing Id-bound ad')
            if row[33]!=38500 or not str(row[18] or '').strip():raise RuntimeError('Target feed price/photo unverified')
            if not ('мехатроник' in str(row[23]).lower() and 'dq200' in str(row[23]).lower()):
                raise RuntimeError('Target title unsupported')
            newrow=list(row)
            newrow[23]="Мехатроник DQ200 с новыми соленоидами Bosch"
        finally:nw.close()
        # Read the CURRENT published feed, not a potentially stale local copy.
        r=requests.get(BASE,timeout=60)
        r.raise_for_status()
        if len(r.content)<20000 or r.content[:2]!=b'PK':
            raise RuntimeError("Current public Avito autoload feed unrecognized")
        original=io.BytesIO(r.content)
        book=load_workbook(original)
        if 'Объявления' not in book.sheetnames:raise RuntimeError("Published feed sheet missing")
        ws=book['Объявления']
        old=rows(ws)
        if len(old)<100:raise RuntimeError("Published feed suspiciously small")
        if SKU+'-av' in old:raise RuntimeError("A different target Id already exists")
        REPORT.update(published_feed_rows_before=len(old),published_feed_sha256_before=hashlib.sha256(r.content).hexdigest(),
                      target_in_published_feed=SKU in old,target_name=newrow[23],target_price=38500,
                      target_media_present=bool(newrow[18]),candidate_rows=stats.get('written'))
        if SKU in old:
            idx,rr=old[SKU]
            if str(rr[33])!='38500':raise RuntimeError('Existing published price differs; stop')
            if str(rr[18] or '').strip()!=str(newrow[18] or '').strip():raise RuntimeError('Existing media changed; stop')
            # If already restored, leave feed untouched.
            REPORT.update(status='already_in_feed',row=idx,other_rows_preserved=True)
            save();return
        new_index=ws.max_row+1
        for i,value in enumerate(newrow,1):
            if value is not None:ws.cell(row=new_index,column=i,value=value)
        # Safety: only the target row may have changed, every original cell retained.
        after=rows(ws)
        if set(after)!=(set(old)|{SKU}) or any(after[k][1]!=old[k][1] for k in old):
            raise RuntimeError('Existing Avito rows mutated')
        if after[SKU][1][33]!=38500:raise RuntimeError('Target price unexpectedly altered')
        REPORT.update(status='ready_to_publish',new_row=new_index,published_feed_rows_after=len(after),
                      feed_row_changes=1,other_rows_preserved=True)
        save()
        target=ROOT/'data/avito_feed.xlsx'
        book.save(target)
        link=upload_file(str(target),filename='avito_feed.xlsx',retries=2)
        if link.split('?')[0]!=BASE:raise RuntimeError("Stable URL changed")
        REPORT.update(status='submitted_to_avito_autoload_source',uploaded_url=BASE,
                      upload_file_sha256=filehash(target),release_uploaded=True)
        save()
        verified=False
        for i in range(8):
            time.sleep(4)
            try:
                rr=requests.get(BASE,timeout=40)
                if rr.ok and hashlib.sha256(rr.content).hexdigest()==filehash(target):
                    verified=True;break
            except requests.RequestException:pass
        REPORT.update(status='feed_published_awaiting_avito_processing' if verified else 'feed_uploaded_cdn_not_verified',
                      public_feed_verified=verified,published_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        save()
    except Exception as e:
        REPORT.update(status='blocked_or_uncertain',error_type=type(e).__name__,error=str(e)[:450])
        save();raise
if __name__=='__main__':main()
