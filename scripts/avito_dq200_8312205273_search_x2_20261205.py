"""Set only search-audience multiplier to 2 for exact Avito 8312205273."""
import os,sys,json,io,re,zipfile
from pathlib import Path
from posixpath import normpath,join
from xml.etree import ElementTree as ET
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter,column_index_from_string
ROOT=Path(__file__).resolve().parents[1];os.chdir(ROOT);sys.path.insert(0,str(ROOT))
from scripts import avito_boards_listing_20261127 as b
from scripts import avito_dq200_watermarks_20261126 as books
from scripts.apply_dq200_prices_20261120 import gh,rename_asset,validate_workbook_delta
import avito_client as av, avito_feed as af, content_pipeline as p
KEY="0am325025H";ID=8312205273;ASSET="avito_feed.xlsx"
OUT=ROOT/"data/avito_dq200_8312205273_search_x2_20261205_result.json"
BEFORE=ROOT/"data/avito_dq200_8312205273_search_x2_20261205_before.xlsx"
AFTER=ROOT/"data/avito_dq200_8312205273_search_x2_20261205.xlsx"
LOCAL=ROOT/"data/avito_feed.xlsx"
require=b.require
def save(state,*paths):
    state["updated_at_utc"]=p.stamp();p.write_json(OUT,state);p.checkpoint([OUT,*paths],live=True)
    print("DQ200_SEARCH_X2",json.dumps(state,ensure_ascii=False),flush=True)
def row(raw):
    books.patcher.SKU=KEY;books.patcher.AV=ID
    return books.patcher.avito_row(raw)
def header(raw):
    wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=False)
    try:
        ws=wb[af.SHEET_ADS]
        values=list(ws.iter_rows(min_row=1,max_row=4,values_only=True))
        hits=set()
        for vals in values:
            for i,v in enumerate(vals,1):
                t=str(v or "").strip()
                if t=="PromoBidcorrectionsPlacement" or t.casefold()=="аудитория из поиска":hits.add(i)
        return values,hits
    finally:wb.close()
def patch(raw):
    rows,cols=header(raw)
    require(len(cols)==1,"Audience column unavailable/ambiguous; headers="+json.dumps(rows,ensure_ascii=False,default=str)[:16000])
    col=next(iter(cols));n,before=row(raw)
    require(int(before[af.COL_PRICE-1])==33500,"Target price differs")
    prior=before[col-1] if len(before)>=col else None
    require(prior in (None,"",1,2,3,"1","2","3",1.0,2.0,3.0),"Unexpected audience multiplier")
    if str(prior) in ("2","2.0"):return raw,col,prior
    with zipfile.ZipFile(io.BytesIO(raw)) as src:
        ns={"m":"http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        root=ET.fromstring(src.read("xl/workbook.xml"))
        sheets=[x for x in root.findall("m:sheets/m:sheet",ns) if x.get("name")==af.SHEET_ADS]
        require(len(sheets)==1,"Sheet missing")
        rid=sheets[0].get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        rels=ET.fromstring(src.read("xl/_rels/workbook.xml.rels"));hits=[r for r in rels if r.get("Id")==rid]
        require(len(hits)==1,"Sheet relationship missing")
        target=hits[0].get("Target");sheet=target.lstrip("/") if target.startswith("/") else normpath(join("xl",target))
        require(sheet.startswith("xl/worksheets/"),"Unexpected sheet path")
    address=get_column_letter(col)+str(n);buf=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src,zipfile.ZipFile(buf,"w") as dst:
        for info in src.infolist():
            data=src.read(info.filename)
            if info.filename==sheet:
                text=data.decode()
                blocks=list(re.finditer(r'<row\b[^>]*\br="'+str(n)+r'"[^>]*>.*?</row>',text,re.S))
                require(len(blocks)==1,"Target row not unique")
                block=blocks[0];old=block.group()
                cells=list(re.finditer(r'<c\b[^>]*\br="([A-Z]+[0-9]+)"[^>]*(?:/>|>.*?</c>)',old,re.S))
                matches=[m for m in cells if m.group(1)==address]
                require(len(matches)<=1,"Target cell duplicated")
                newcell='<c r="'+address+'" t="n"><v>2</v></c>'
                if matches:
                    m=matches[0];new=old[:m.start()]+newcell+old[m.end():]
                else:
                    following=[m for m in cells if column_index_from_string(re.match("[A-Z]+",m.group(1)).group())>col]
                    at=following[0].start() if following else old.rfind("</row>")
                    new=old[:at]+newcell+old[at:]
                data=(text[:block.start()]+new+text[block.end():]).encode()
            dst.writestr(info,data)
    updated=buf.getvalue();validate_workbook_delta(raw,updated,[address],sheet)
    nn,after=row(updated);expected=list(before)
    while len(expected)<col:expected.append(None)
    expected[col-1]=2
    require(nn==n and tuple(expected)==after,"Non-audience target field changed")
    return updated,col,prior
def main():
    state={"avito_id":ID,"feed_id":KEY,"requested_search_multiplier":2,"other_ads_modified":0,"regional_bid_changes":0,"price_changes":0,"photo_changes":0,"paid_services_purchased":0,"forced_imports":0}
    try:
        require(os.getenv("GITHUB_REF")=="refs/heads/main","Main only");p.current_main()
        if OUT.exists():
            saved=json.loads(OUT.read_text());require(not saved.get("publication_intent"),"Prior publication unresolved; no blind retry")
        books.exact_binding(KEY,ID)
        snap=b.listing_snapshot();live=snap.get(ID)
        require(live and live.get("status")=="active" and int(live.get("price") or 0)==33500,"Exact live target differs")
        state["live_item_before"]=live
        for ident in (ID,8477970233):
            try:state["cpx_before_"+str(ident)]=av._request("GET",f"/cpxpromo/1/getBids/{ident}",retries=1)
            except Exception as ex:state["cpx_error_"+str(ident)]=type(ex).__name__
        schema=b.autoload_read("/autoload/v1/user-docs/node/transmissiia_i_privod/fields")
        fields=[x for x in schema.get("fields",[]) if x.get("tag")=="PromoBidcorrectionsPlacement"]
        require(len(fields)==1 and fields[0].get("label")=="Аудитория из поиска","Official field schema differs")
        state["official_field_schema"]=fields[0]
        profile=b.profile();fingerprint=b.account_config_fingerprint(profile)
        require(sum(f["feed_url"]==b.BASE+ASSET for f in profile["feeds_data"])==1,"Primary source not uniquely registered")
        release=gh("GET","/releases/tags/product-photos").json();asset,original=books.stable(release,ASSET)
        updated,col,prior=patch(original)
        local_before=LOCAL.read_bytes();local_after,local_col,local_prior=patch(local_before)
        require(col==local_col,"Local template column differs")
        state.update(audience_column=col,previous_source_multiplier=prior,old_asset_id=asset["id"],before_sha=b.sha(original),after_sha=b.sha(updated))
        if updated==original:
            state.update(status="search_x2_already_in_registered_feed",public_feed_verified=True);save(state);return
        other={f["feed_url"]:b.sha(b.public_bytes(f["feed_url"])) for f in profile["feeds_data"] if f["feed_url"]!=b.BASE+ASSET}
        BEFORE.write_bytes(original);AFTER.write_bytes(updated);state["status"]="validated_audience_cell_only";save(state,BEFORE,AFTER)
        stage="avito_feed.dq200_searchx2_20261205_"+b.sha(updated)[:16]+".xlsx"
        backup="avito_feed.before_dq200_searchx2_20261205_"+str(asset["id"])+".xlsx"
        b.upload_asset(release,stage,updated,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        current=gh("GET","/releases/tags/product-photos").json();staged=b.release_asset(current,stage);now=b.release_asset(current,ASSET)
        require(now["id"]==asset["id"] and b.exact_asset_bytes(now)==original,"Concurrent source update")
        require(not any(x.get("name")==backup for x in current["assets"]),"Backup collision")
        require(b.account_config_fingerprint(b.profile())==fingerprint and all(b.sha(b.public_bytes(url))==digest for url,digest in other.items()),"Protected source changed")
        state.update(status="publication_intent",publication_intent=True,staged_asset_id=staged["id"],backup_name=backup);save(state)
        p.current_main();rename_asset(asset["id"],backup)
        try:rename_asset(staged["id"],ASSET)
        except Exception:
            latest=gh("GET","/releases/tags/product-photos").json()
            if not any(x.get("name")==ASSET for x in latest["assets"]):rename_asset(asset["id"],ASSET)
            raise
        final,raw=books.stable(gh("GET","/releases/tags/product-photos").json(),ASSET)
        require(final["id"]==staged["id"] and raw==updated,"Published feed differs")
        require(b.account_config_fingerprint(b.profile())==fingerprint and all(b.sha(b.public_bytes(url))==digest for url,digest in other.items()),"Protected source changed")
        require(LOCAL.read_bytes()==local_before,"Local source changed");LOCAL.write_bytes(local_after)
        state.update(status="search_x2_published_waiting_avito_import",public_feed_verified=True,published_asset_id=final["id"],only_audience_cell_changed=True,regional_bids_unchanged=True)
        save(state,LOCAL,BEFORE,AFTER)
    except Exception as ex:
        state.update(status="blocked_or_unverified",error_type=type(ex).__name__)
        if isinstance(ex,ValueError):state["error"]=str(ex)[:18000]
        save(state);raise
if __name__=="__main__":main()
