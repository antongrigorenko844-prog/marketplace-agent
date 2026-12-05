"""Change only owner-requested title of existing Avito 8312205273."""
import os,sys,json,io,re,zipfile,time
from pathlib import Path
from posixpath import normpath,join
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from openpyxl.utils import get_column_letter
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts import avito_dq200_watermarks_20261126 as books
from scripts.apply_dq200_prices_20261120 import gh,rename_asset,validate_workbook_delta
import avito_feed as af
import content_pipeline as p
require=b.require
KEY="0am325025H"
ID=8312205273
OLD="Мехатроник DSG7 DQ200 0AM/0CW проверен на АВТО"
NEW="Мехатроник DSG7 DQ200 0AM цена БЕЗ обмена"
ASSET="avito_feed.xlsx"
OUT=ROOT/"data/avito_dq200_title41_20261205_result.json"
BEFORE=ROOT/"data/avito_dq200_title41_20261205_before.xlsx"
AFTER=ROOT/"data/avito_dq200_title41_20261205.xlsx"
LOCAL=ROOT/"data/avito_feed.xlsx"
def row_exact(raw):
    books.patcher.SKU=KEY;books.patcher.AV=ID
    return books.patcher.avito_row(raw)
def patch_title(raw,n,desired):
    import avito_feed as af
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        root=ET.fromstring(z.read('xl/workbook.xml'));ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
        sheets=[x for x in root.findall('m:sheets/m:sheet',ns) if x.get('name')==af.SHEET_ADS];require(len(sheets)==1,'Exact worksheet missing')
        rid=sheets[0].get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        rels=ET.fromstring(z.read('xl/_rels/workbook.xml.rels'));hits=[r for r in rels if r.get('Id')==rid];require(len(hits)==1,'Worksheet relationship missing')
        target=hits[0].get('Target');sheet=target.lstrip('/') if target.startswith('/') else normpath(join('xl',target));require(sheet.startswith('xl/worksheets/') and sheet in z.namelist(),'Worksheet path invalid')
    cell=get_column_letter(af.COL_TITLE)+str(n);buf=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src,zipfile.ZipFile(buf,'w') as dst:
        for item in src.infolist():
            b=src.read(item.filename)
            if item.filename==sheet:
                txt=b.decode();hits=list(re.finditer(r'<c\b[^>]*\br="'+cell+r'"[^>]*>.*?</c>',txt,flags=re.S))
                require(len(hits)==1,'Target media cell not unique')
                m=hits[0];prior=m.group();require('inlineStr' in prior,'Unexpected media cell format')
                updated,k=re.subn(r'(<t(?:\s[^>]*)?>).*?(</t>)',lambda x:x.group(1)+escape(desired)+x.group(2),prior,flags=re.S);require(k==1,'Media text not unique')
                b=(txt[:m.start()]+updated+txt[m.end():]).encode()
            dst.writestr(item,b)
    new=buf.getvalue();validate_workbook_delta(raw,new,[cell],sheet)
    i,a=row_exact(raw);j,b=row_exact(new);require(i==j==n and b[af.COL_TITLE-1]==desired,'Avito media cell readback mismatch')
    a=list(a);a[af.COL_TITLE-1]=desired;require(tuple(a)==b,'Unrelated Avito row changed')
    return new
def patch(raw):
    n,row=row_exact(raw)
    require(float(row[af.COL_PRICE-1])==33500,"Protected price differs")
    require(len(str(row[af.COL_IMAGE_URLS-1] or "").splitlines())==7,"Protected gallery differs")
    title=str(row[af.COL_TITLE-1] or "")
    require(title==NEW or title.casefold()==OLD.casefold(),"Unexpected old title: "+title)
    return raw if title==NEW else patch_title(raw,n,NEW)
def save(state,*paths):
    state["updated_at_utc"]=p.stamp();p.write_json(OUT,state);p.checkpoint([OUT,*paths],live=True)
    print("DQ200_TITLE41",json.dumps(state,ensure_ascii=False),flush=True)
def readback(state):
    try:
        snap=b.listing_snapshot()
        item=snap.get(ID)
        state["live_item"]=item
        state["live_title_verified"]=bool(item and item.get("title")==NEW and item.get("status")=="active" and int(item.get("price") or 0)==33500)
        state["related_34900_live_item"]=snap.get(8595362734)
        if state["live_title_verified"]:state["status"]="live_title_verified"
    except Exception as ex:state["readback_error_type"]=type(ex).__name__
def main():
    require(os.getenv("GITHUB_REF")=="refs/heads/main","Main only")
    p.current_main()
    require(len(NEW)==41,"Expected 41 characters")
    books.exact_binding(KEY,ID)
    live=b.listing_snapshot().get(ID)
    require(live and live.get("status")=="active" and int(live.get("price") or 0)==33500,"Live target differs")
    state=json.loads(OUT.read_text()) if OUT.exists() else {"feed_id":KEY,"avito_id":ID,"requested_title":NEW,"title_characters":41,"title_only":True,"other_ads_modified":0,"price_changes":0,"photo_changes":0,"promotion_changes":0,"forced_imports":0}
    require(state.get("avito_id")==ID and state.get("requested_title")==NEW,"Scope differs")
    profile=b.profile();fingerprint=b.account_config_fingerprint(profile)
    require(sum(f["feed_url"]==b.BASE+ASSET for f in profile["feeds_data"])==1,"Primary feed not uniquely registered")
    release=gh("GET","/releases/tags/product-photos").json()
    asset,original=books.stable(release,ASSET)
    updated=patch(original)
    local_before=LOCAL.read_bytes();local_after=patch(local_before)
    if updated==original:
        state.update(status="title_already_in_registered_feed",public_feed_verified=True,published_asset_id=asset["id"])
        readback(state);save(state);return
    require(not state.get("publication_intent"),"Prior publication unresolved; no blind retry")
    others={f["feed_url"]:b.sha(b.public_bytes(f["feed_url"])) for f in profile["feeds_data"] if f["feed_url"]!=b.BASE+ASSET}
    BEFORE.write_bytes(original);AFTER.write_bytes(updated)
    state.update(status="validated_title_only",previous_title=row_exact(original)[1][af.COL_TITLE-1],before_sha=b.sha(original),after_sha=b.sha(updated),old_asset_id=asset["id"])
    save(state,BEFORE,AFTER)
    stage="avito_feed.dq200_title41_20261205_"+b.sha(updated)[:16]+".xlsx"
    backup="avito_feed.before_dq200_title41_20261205_"+str(asset["id"])+".xlsx"
    b.upload_asset(release,stage,updated,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    current=gh("GET","/releases/tags/product-photos").json()
    staged=b.release_asset(current,stage);now=b.release_asset(current,ASSET)
    require(now["id"]==asset["id"] and b.exact_asset_bytes(now)==original,"Concurrent source update")
    require(not any(x.get("name")==backup for x in current["assets"]),"Backup collision")
    require(b.account_config_fingerprint(b.profile())==fingerprint and all(b.sha(b.public_bytes(url))==digest for url,digest in others.items()),"Other source changed")
    state.update(status="publication_intent",publication_intent=True,backup_name=backup,staged_asset_id=staged["id"]);save(state)
    p.current_main();rename_asset(asset["id"],backup)
    try:rename_asset(staged["id"],ASSET)
    except Exception:
        latest=gh("GET","/releases/tags/product-photos").json()
        if not any(x.get("name")==ASSET for x in latest["assets"]):rename_asset(asset["id"],ASSET)
        raise
    final,final_raw=books.stable(gh("GET","/releases/tags/product-photos").json(),ASSET)
    require(final["id"]==staged["id"] and final_raw==updated,"Published feed differs")
    require(b.account_config_fingerprint(b.profile())==fingerprint and all(b.sha(b.public_bytes(url))==digest for url,digest in others.items()),"Protected source changed")
    require(LOCAL.read_bytes()==local_before,"Local feed changed concurrently")
    LOCAL.write_bytes(local_after)
    state.update(status="title_published_waiting_avito_import",public_feed_verified=True,published_asset_id=final["id"],only_title_cell_changed=True,other_cells_unchanged=True)
    readback(state);save(state,BEFORE,AFTER,LOCAL)
if __name__=="__main__":main()
