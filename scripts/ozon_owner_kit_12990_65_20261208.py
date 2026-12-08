"""Owner-approved ONE Ozon DQ200 plate-repair-kit price/stock change, 2026-12-08.

Only SKU 0am325025:
* price and min_price = 12990 RUB, preserve 19500 old_price, auto flags and promos
* FBS stock = 65 units on the existing configured warehouse
* preserve FBO stock and all unrelated SKUs
* persist owner-approved workbook changes after verified API readback
* sleeve-containing kits remain on existing sales hold

Do not repeat an uncertain seller mutation. Price is authorized through the
persisted one-SKU ozon_control_guard decision (not an unguarded API request).
"""
from __future__ import annotations
import argparse,copy,json,os,sys,time
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import ozon_client as oz
import ozon_control_guard as guard
import ozon_owner_kit_20261208 as kit
from config import config
from stock_transaction import assert_stock_ready
from sales_availability import PAUSED_OFFER_IDS

REPORT=ROOT/"data/ozon_owner_kit_20261208/result.json"
CAT=ROOT/"data/ozon_catalog.xlsx"
MASTER=ROOT/"data/master_control.xlsx"
FIELDS=kit.FIELDS

def require(x,msg):
    if not x:raise RuntimeError(msg)

def stamp():
    return datetime.now(timezone.utc).isoformat()

def num(v):
    return Decimal(str(v))

def save(data):
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    tmp=REPORT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(REPORT)
    # The journal is persisted BEFORE every external write.
    from subprocess import run
    run(["bash",".github/scripts/save_data.sh",str(REPORT)],check=True,timeout=165)

def live_price():
    rows=oz.get_prices_and_stocks([kit.SKU])
    require(len(rows)==1 and rows[0].get("offer_id")==kit.SKU
            and int(rows[0].get("product_id") or 0)==kit.PRODUCT_ID,
            "Ozon returned ambiguous product identity")
    v=rows[0].get("price") or {}
    require(all(field in v for field in FIELDS),"Missing commercial field in Ozon readback")
    return {"decision_id":kit.DECISION_ID,"source":"live_Ozon_API_readback",
            "verified":True,"observed_at":stamp(),"product_id":kit.PRODUCT_ID,
            "fields":{k:v[k] for k in FIELDS}}

def price_is_target(obs):
    x=obs["fields"]
    return (num(x["price"])==kit.TARGET and num(x["min_price"])==kit.TARGET
           and num(x["old_price"])==kit.OLD_PRICE
           and x["currency_code"]=="RUB"
           and x["auto_action_enabled"] is False
           and x["auto_add_to_ozon_actions_list_enabled"] is False)

def live_fbs():
    rows=oz.get_stocks([kit.SKU])
    require(len(rows)==1 and rows[0].get("offer_id")==kit.SKU,
            "Ozon FBS readback unavailable")
    stocks=rows[0].get("stocks") or []
    fbs=[r for r in stocks if r.get("type")=="fbs"]
    require(fbs,"No FBS stock row for exact Ozon product")
    return {"present":sum(int(r.get("present") or 0) for r in fbs),
            "reserved":sum(int(r.get("reserved") or 0) for r in fbs),
            "fbo_present":sum(int(r.get("present") or 0) for r in stocks if r.get("type")=="fbo")}

def workbook_snapshot(path,col1,col2):
    wb=load_workbook(path,read_only=True,data_only=True)
    try:
        ws=wb["Товары"] if path==MASTER else wb.active
        hits=[]
        for row in ws.iter_rows(min_row=2,values_only=True):
            if row and str(row[0] or "")==kit.SKU:
                hits.append({"price":row[col1-1],"quantity":row[col2-1]})
        require(len(hits)==1,"Wrong workbook SKU identity "+path.name)
        return hits[0]
    finally:
        wb.close()

def patch_workbook(path,price_col,qty_col):
    wb=load_workbook(path)
    try:
        ws=wb["Товары"] if path==MASTER else wb.active
        hits=[r for r in range(2,ws.max_row+1) if str(ws.cell(r,1).value or "")==kit.SKU]
        require(len(hits)==1,"Wrong workbook SKU identity")
        idx=hits[0]
        prior_price=ws.cell(idx,price_col).value
        prior_qty=ws.cell(idx,qty_col).value
        require(num(prior_price) in (Decimal(kit.CURRENT),Decimal(kit.TARGET)),
                "Workbook price changed, do not override")
        require(int(prior_qty or 0)>=0,"Invalid prior workbook inventory")
        ws.cell(idx,price_col).value=kit.TARGET
        ws.cell(idx,qty_col).value=kit.STOCK_FBS
        # Preservation of old_price, WB price, photos and other products:
        # only two exact cells changed in the two named XLSX files.
        wb.save(path)
        return {"prior_price":prior_price,"prior_stock":prior_qty,
                "new_price":kit.TARGET,"new_stock":kit.STOCK_FBS}
    finally:wb.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--execute",action="store_true")
    args=p.parse_args()
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Only production main")
    require(not (set(PAUSED_OFFER_IDS)&{kit.SKU}),"Sale hold conflicts with target")
    require({"0am325025u","0am325025z","0am325091e-set","0am325091f-set"} <= set(PAUSED_OFFER_IDS),
            "Sold-out sleeve kits must remain on hold")
    require(kit.SKU not in ("0am325025u","0am325025z"),"Wrong kit")
    plan=json.loads(kit.DEFAULT_PLAN.read_text(encoding="utf-8"))
    kit.validate_approved_plan(plan)
    assert_stock_ready(config.db_path)
    before_price=live_price();before_fbs=live_fbs()
    before_cat=workbook_snapshot(CAT,4,8)
    before_master=workbook_snapshot(MASTER,8,10)
    report={"owner_approved":True,"sku":kit.SKU,"product_id":kit.PRODUCT_ID,
            "started_utc":stamp(),"status":"preflight","price_before":before_price,
            "stock_before":before_fbs,"workbooks_before":{"catalog":before_cat,"master":before_master},
            "intended_price":12990,"intended_fbs_stock":65,
            "other_sku_writes":0,"fbo_stock_writes":0,
            "sleeve_kit_writes":0,"price_write_attempted":False,"stock_write_attempted":False}
    if REPORT.exists():
        prior=json.loads(REPORT.read_text(encoding="utf-8"))
        # Do not replay an uncertain prior mutation from another workflow run.
        report=prior
        report["last_readback_utc"]=stamp()
        report["price_latest"]=before_price
        report["stock_latest"]=before_fbs
        report["status"]="verified" if (price_is_target(before_price) and before_fbs["present"]==65 and before_cat=={"price":kit.TARGET,"quantity":kit.STOCK_FBS} and before_master=={"price":kit.TARGET,"quantity":kit.STOCK_FBS}) else "prior_attempt_requires_manual_reconciliation"
        save(report)
        require(report["status"]=="verified","Previous mutation unresolved; no retry")
        return
    save(report)
    if not args.execute:
        report["status"]="dryrun_no_mutations";save(report)
        return
    if not price_is_target(before_price):
        kit.validate_kit_request({"sku":kit.SKU,"initial_verified":before_price},
                                 "price","/v1/product/import/prices",kit.exact_payload())
        runtime,request=kit.recorded_runtime(plan,before_price)
        report["price_write_attempted"]=True
        report["status"]="price_write_intent";report["price_request_sha256"]=request["payload_sha256"]
        save(report)
        try:
            with guard.approved_request(kit.DECISION_ID,kit.SKU,request["request_id"],plan=runtime):
                reply=oz._post(request["path"],request["payload"],retries=1)
            report["price_api_acknowledged"]=bool(reply.get("result"))
        except Exception as e:
            report["price_transport_error_type"]=type(e).__name__
        save(report)
    price_after=None
    for delay in (0,3,6,12,20):
        if delay:time.sleep(delay)
        try:
            price_after=live_price()
            if price_is_target(price_after):break
        except Exception as e:report["price_readback_error_type"]=type(e).__name__
    report["price_after"]=price_after
    if price_after is None or not price_is_target(price_after):
        report["status"]="price_unverified_stock_not_written"
        save(report)
        raise RuntimeError("Ozon price change not verified; stock unchanged")

    # An owner-supplied physical 65 units is a deliberate reset. Only the FBS
    # warehouse configured for this owner is sent to /v2/products/stocks.
    if before_fbs["present"] != kit.STOCK_FBS:
        warehouse=int(os.getenv("OZON_WAREHOUSE_ID") or "0")
        require(warehouse>0,"Ozon FBS warehouse ID is missing")
        report["stock_write_attempted"]=True
        report["status"]="stock_write_intent";report["warehouse_id"]=warehouse
        save(report)
        try:
            result=oz.update_stocks([{"offer_id":kit.SKU,"stock":kit.STOCK_FBS,
                                     "warehouse_id":warehouse}],retries=1)
            rows=result.get("result") or []
            report["stock_api_acknowledged"]=len(rows)==1 and rows[0].get("offer_id")==kit.SKU and rows[0].get("updated") is True and not rows[0].get("errors")
            report["stock_api_error_codes"]=[x.get("code") for row in rows
                                              for x in (row.get("errors") or []) if isinstance(x,dict)]
        except Exception as e:
            report["stock_transport_error_type"]=type(e).__name__
        save(report)
    stock_after=None
    for delay in (0,3,7,13):
        if delay:time.sleep(delay)
        try:
            stock_after=live_fbs()
            if stock_after["present"]==kit.STOCK_FBS:break
        except Exception as e:report["stock_readback_error_type"]=type(e).__name__
    report["stock_after"]=stock_after
    if not stock_after or stock_after["present"]!=kit.STOCK_FBS:
        report["status"]="price_verified_stock_unverified";save(report)
        raise RuntimeError("Ozon stock readback not 65; do not claim success")

    require(price_is_target(live_price()),"Ozon price drifted during stock update")
    # Persist the only two canonical XLSX rows once both API values match.
    report["status"]="both_marketplace_fields_verified"
    save(report)
    report["workbooks_after"]={
        "catalog":patch_workbook(CAT,4,8),
        "master":patch_workbook(MASTER,8,10)}
    require(workbook_snapshot(CAT,4,8)=={"price":kit.TARGET,"quantity":kit.STOCK_FBS},
            "Catalogue workbook did not persist")
    require(workbook_snapshot(MASTER,8,10)=={"price":kit.TARGET,"quantity":kit.STOCK_FBS},
            "Master workbook did not persist")
    report["status"]="workbook_changes_staged"
    save(report)
    from subprocess import run
    run(["bash",".github/scripts/save_data.sh",
         str(CAT.relative_to(ROOT)),str(MASTER.relative_to(ROOT))],check=True,timeout=180)
    report["status"]="verified"
    report["completed_utc"]=stamp()
    save(report)
    print("OWNER_KIT_12990_65_VERIFIED",json.dumps({"sku":kit.SKU,"price":12990,
          "FBS":65,"FBO_UNTOUCHED":True,"sleeves_on_hold":True},
         ensure_ascii=False),flush=True)

if __name__=="__main__":
    main()
