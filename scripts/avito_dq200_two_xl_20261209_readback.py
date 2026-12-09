"""Read-only Avito API XL activation check for the two owner-approved DQ200 ads.

Never sends paid VAS requests. Checks the originally purchased service
operation ids, not any other advertisement or promotion settings.
"""
from __future__ import annotations
import json, os, sys, time
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import avito_client as av
import content_pipeline as p
from scripts.avito_dq200_two_xl_20261209 import (
    TARGETS, OUT, now, require, read_xl, get_user, item_info, save,
)

def main():
    require(os.environ.get("GITHUB_REF")=="refs/heads/main","Main branch required")
    j=json.loads(OUT.read_text(encoding="utf-8"))
    require(j.get("operation")=="LEOPARTS_DQ200_2_XL_20261209"
            and set(j.get("items",{}))==set(map(str,TARGETS)),
            "Unrecognized owner-approved XL receipt")
    for ident in TARGETS:
        rec=j["items"][str(ident)]
        require((rec.get("operation_id") is not None
                 or rec.get("status")=="xl_active_verified"),
                "Cannot read back an XL with no API order: "+str(ident))
    uid=get_user()
    for attempt in range(3):
        for ident in TARGETS:
            rec=j["items"][str(ident)]
            res=read_xl(item_info(uid,ident))
            rec["last_readback_utc"]=now()
            if res["active"]:
                rec["status"]="xl_active_verified"
                rec["xl_finish_time"]=res["finish_time"]
                rec["verified_at_utc"]=now()
            elif rec["status"]!="xl_active_verified":
                rec["status"]="xl_ordered_pending_activation"
        if all(j["items"][str(ident)]["status"]=="xl_active_verified" for ident in TARGETS):
            break
        if attempt<2:
            time.sleep(8)
    if all(j["items"][str(ident)]["status"]=="xl_active_verified" for ident in TARGETS):
        j["status"]="both_xl_active_verified"
    else:
        j["status"]="both_xl_ordered_waiting_activation"
    j["readback_only"]=True
    j["readback_verified_at_utc"]=now()
    save(j)
    print("XL_DQ200_READBACK",j["status"],flush=True)

if __name__=="__main__":
    main()
