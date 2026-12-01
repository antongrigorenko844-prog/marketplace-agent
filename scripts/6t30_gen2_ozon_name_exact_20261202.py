"""Guarded one-product Ozon full import to correct Gen2 6-solenoid name.
All source fields read LIVE. Only name and attribute 4180 may change.
Price, VAT, dimensions, media, other attributes and category must be identical.
"""
import json,time,sys
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import ozon_client as oz
import catalog_editor as editor
OFFER="6t30-solenoids-gen2"
SKU="6443690337"
PID=7089359257
TARGET="Соленоиды АКПП 6T30 6T40 6T45 6T50 Gen2, 6 шт"
OLD="Соленоиды АКПП 6T30 6T40 6T45 6T50 Gen2, 7 шт"
OUT=ROOT/"data/6t30_gen2_ozon_name_exact_result_20261202.json"
report={"offer_id":OFFER,"sku":SKU,"product_id":PID,"requested_name":TARGET,"status":"started","price_delta":0,"stock_api_writes":0,"other_sku_writes":0}
def now():return datetime.now(timezone.utc).isoformat()
def save():OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+"\n");print("OZON_GEN2_NAME",json.dumps(report,ensure_ascii=False,default=str)[:4500],flush=True)
def one(items):
    m=[x for x in items if x.get("offer_id")==OFFER]
    if len(m)!=1:raise RuntimeError("Ozon offer not unique")
    return m[0]
def current():
    row=one(oz.get_product_names([OFFER]))
    info=one(oz.get_product_info_list([OFFER]))
    if int(row.get("id") or row.get("product_id") or 0)!=PID or str(info.get("sku"))!=SKU or int(info.get("id") or 0)!=PID:
        raise RuntimeError("Product identity drift")
    return row,info
def val(row,id):
    x=[a for a in row.get("attributes",[]) if a.get("id")==id]
    if len(x)>1:raise RuntimeError("Duplicate attribute "+str(id))
    return str(x[0].get("values",[{}])[0].get("value") or "") if x and x[0].get("values") else ""
def urls(row):
    x=row.get("primary_image") or []
    if isinstance(x,str):x=[x]
    return x+list(row.get("images") or [])
def attrs(row):
    return {a["id"]:a.get("values",[]) for a in row.get("attributes",[])}
def main():
    report["started_at"]=now();save()
    try:
        row,info=current()
        if row.get("description_category_id")!=17028756 or row.get("type_id")!=970984897:
            raise RuntimeError("Category changed")
        if (info.get("statuses") or {}).get("status_name")!="Продаётся":
            raise RuntimeError("Product no longer selling")
        if val(row,8513)!="6" or "6 шт" not in val(row,4384):
            raise RuntimeError("6-piece content not confirmed")
        if len(urls(row))!=1:raise RuntimeError("Gallery is no longer one image; stop")
        if val(row,4180) not in (OLD,TARGET) or row.get("name") not in (OLD,TARGET):
            raise RuntimeError("Title has unexpected external edit")
        p=one(oz.get_prices_and_stocks([OFFER])).get("price") or {}
        if not isinstance(p,dict) or str(p.get("currency_code"))!="RUB":
            raise RuntimeError("Cannot confirm live RUB price")
        if str(p.get("price")) not in ("19880","19880.0","19880.00") or float(p.get("old_price") or 0)!=0 or (p.get("vat") is None or float(p.get("vat"))!=0):
            raise RuntimeError("Live price/VAT unexpected; stop")
        if row.get("color_image") or row.get("complex_attributes") or row.get("pdf_list"):
            raise RuntimeError("Complex media or PDF requires manual reconciliation")
        if row.get("name")==TARGET and val(row,4180)==TARGET:
            report.update(status="verified_already_correct",name=row.get("name"),verified_at=now())
            save();return
        if row.get("name")!=OLD:raise RuntimeError("Old title changed unexpectedly")
        details={"price":{"price":p["price"],"old_price":p.get("old_price",0),"vat":p.get("vat",0),"currency_code":p.get("currency_code","RUB")}}
        payload=editor._build_one_item(row,details,{"name":TARGET})
        original_attrs=attrs(row)
        new_attrs=attrs(payload)
        delta={str(k):[original_attrs.get(k),new_attrs.get(k)] for k in set(original_attrs)|set(new_attrs) if original_attrs.get(k)!=new_attrs.get(k)}
        if any(int(k)!=4180 for k in delta):raise RuntimeError("Non-title attribute changes: "+str(delta)[:700])
        if val(payload,4180)!=TARGET:raise RuntimeError("Name mirror not updated")
        if payload["offer_id"]!=OFFER or payload["name"]!=TARGET or len(urls(payload))!=1:
            raise RuntimeError("Incorrect import identity/name/gallery")
        checks=["description_category_id","type_id","depth","width","height","weight","weight_unit","dimension_unit","barcode","color_image","pdf_list"]
        for k in checks:
            before=row.get(k)
            if k=="barcode":before=before or ""
            if k in ("weight_unit","dimension_unit"):before=before or ("g" if k=="weight_unit" else "mm")
            if k in ("pdf_list",):before=before or []
            if payload.get(k)!=before:
                raise RuntimeError("Protected field drift "+k+": "+str([before,payload.get(k)])[:200])
        if urls(payload)!=urls(row):raise RuntimeError("Gallery changed during import preparation")
        if float(payload["price"])!=float(p["price"]) or float(payload["old_price"])!=float(p.get("old_price") or 0) or float(payload["vat"])!=float(p.get("vat") or 0):
            raise RuntimeError("Price/VAT drift")
        report.update(before_name=row.get("name"),before_name_attribute=val(row,4180),
                      before_quantity=val(row,8513),before_category=row.get("description_category_id"),
                      before_images=urls(row),before_price=p["price"],changed_attr_ids=list(delta.keys()),
                      preflight="passed",submitted=False)
        save()
        ack=oz.import_products([payload],retries=1)
        task=ack.get("task_id") or (ack.get("result") or {}).get("task_id")
        if not task:raise RuntimeError("Ozon did not return task_id: "+str(ack)[:500])
        report.update(submitted=True,task_id=task,status="submitted_pending_readback",ack=ack);save()
        for i in range(1,25):
            time.sleep(8)
            try:
                t=oz.get_import_status(int(task))
                report["task_status"]=t
            except Exception as e:report["task_read_error"]=str(e)[:200]
            row2,info2=current()
            report.update(checks=i,observed_name=row2.get("name"),observed_name_attr=val(row2,4180),
                          observed_quantity=val(row2,8513),observed_gallery=urls(row2),
                          moderate_status=(info2.get("statuses") or {}).get("moderate_status"),
                          last_check=now())
            if row2.get("description_category_id")!=17028756 or row2.get("type_id")!=970984897:
                raise RuntimeError("Category changed after update")
            if urls(row2)!=urls(row):raise RuntimeError("Gallery drift after update")
            if val(row2,8513)!="6":raise RuntimeError("Quantity changed after update")
            if row2.get("name")==TARGET and val(row2,4180)==TARGET:
                price2=one(oz.get_prices_and_stocks([OFFER])).get("price") or {}
                if float(price2.get("price") or 0)!=float(p["price"]):raise RuntimeError("Price changed!")
                report.update(status="verified",verified_at=now(),final_price=price2.get("price"))
                save();return
            if i%4==0:save()
        report["status"]="submitted_pending_readback";save()
    except Exception as exc:
        report.update(status="blocked_or_uncertain",error=str(exc)[:700],error_at=now())
        save()
        raise
if __name__=="__main__":main()
