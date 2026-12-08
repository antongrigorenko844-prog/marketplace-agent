"""Apply nine owner-approved surgical exclusions from live Direct audit 2026-12-08.

Only group-level NegativeKeywords are eligible for an update. Existing group
negatives, campaign negatives, ads, bids, budget, keywords, goals and feed
must be preserved. Before the single permitted API write, checkpoint intent.
After unknown transport status, read back; never blindly resend.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / ".github/scripts"))

import direct_owner_semantics_cleanup_20261203 as previous
import direct_two_groups_parts_negatives_20261122 as writer
from direct_mass_negatives_apply_20261120 import atomic_save, phrases, stable

CID = 716316525
OUT = ROOT / "data/direct_nine_negatives_20261208_result.json"
EVIDENCE = ROOT / "data/direct_semantics_20261202_live.json"

GROUPS = {
    5826171512: "DQ200 | Мехатроники без платы | Поиск",
    5828476541: "DQ200 | Мехатроники общий запрос | Поиск",
}

# (live group ID, exact observed paid search query, negative, 7-day spend RUB)
# Three queries exceed Yandex Direct's seven-word minus-phrase ceiling.
# In those cases, use a narrow unquoted substring (all its words occur
# in the exact paid query), never an overly broad one-word negative.
ROWS = (
    (5828476541, "строение гидроблока дсг dq 200",
     '"строение гидроблока дсг dq 200"', 218.30),
    (5828476541, "ремонт мехатроника dsg 6 dq250",
     '"ремонт мехатроника dsg 6 dq250"', 105.92),
    (5826171512, "авто ру ставропольский край запчасти",
     '"авто ру ставропольский край запчасти"', 91.05),
    (5828476541, "ремонт мехатроника dsg 7 dq500 в пензе цена",
     "ремонт мехатроника dsg 7 dq500", 86.34),
    (5828476541, "dq200 что заливать в мехатроник",
     '"dq200 что заливать в мехатроник"', 67.35),
    (5826171512, "форпост владивосток запчасти контрактные",
     '"форпост владивосток запчасти контрактные"', 58.82),
    (5826171512, "рейтинг запчастей для иномарок по качеству фирмы производители",
     "рейтинг запчастей для иномарок по качеству", 43.82),
    (5828476541, "ошибка мехатроника гидротрансформатора джетта 6 dsg",
     '"ошибка мехатроника гидротрансформатора джетта 6 dsg"', 36.47),
    (5826171512, "как ремонтировать и менять запчасть на автомобилях vag",
     "как ремонтировать менять запчасть автомобилях vag", 34.54),
)

def require(value, message):
    if not value:
        raise RuntimeError(message)

def utc():
    return datetime.now(timezone.utc).isoformat()

def token_count(text):
    return Counter(previous.tokens(text))

def included(need, haystack):
    n, h = token_count(need), token_count(haystack)
    return all(h[x] >= k for x, k in n.items())

def safe_evidence():
    report = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    require(report.get("campaign_id") == CID and report.get("mode") == "read_only"
            and report.get("status") == "complete"
            and not report.get("errors"), "Reviewed Direct audit unavailable")
    require(report.get("dates_msk") == {
        "from": "2026-12-02", "to": "2026-12-08", "incomplete_today": True
    }, "Unexpected audit time window")
    require(str(report.get("checked_utc", "")).startswith("2026-12-08"),
            "Wrong audit date")
    result = report["sections"]["search_queries"]["result"]
    require(result.get("coverage_complete") is True and not result.get("errors"),
            "Search query coverage incomplete")
    require(len(ROWS) == 9 and len({(gid, q) for gid, q, _, _ in ROWS}) == 9,
            "Expected nine distinct queries")
    evidence = []
    for group_id, query, negative, cost in ROWS:
        paid = [x for x in result["most_expensive_queries"] if x.get("query") == query
                and str(x.get("group_id")) == str(group_id)]
        require(len(paid) == 1, "Missing reviewed paid query: " + query)
        row = paid[0]
        require(abs(float(row.get("cost_rub", 0)) - cost) < .011,
                "Reviewed spend changed: " + query)
        require(int(row.get("clicks", 0)) >= 1
                and float(row.get("conversions_reported", 0)) == 0,
                "Not verified as non-converting paid search query: " + query)
        require(bool(negative) and len(previous.tokens(negative)) <= 7
                and len(previous.tokens(negative)) >= 3, "Unsafe negative length")
        is_quoted = negative.startswith('"') and negative.endswith('"')
        require((negative.count('"') == 2) if is_quoted else ('"' not in negative),
                "Malformed Direct negative operator")
        if is_quoted:
            require(token_count(negative) == token_count(query),
                    "Quoted negative doesn't exactly match paid query: " + query)
        else:
            require(included(negative, query),
                    "Narrowed negative doesn't cover all its query words: " + query)
        evidence.append({
            "group_id": group_id, "query": query, "negative": negative,
            "historical_cost_rub": cost, "dates": row.get("dates", []),
        })
    require(round(sum(x["historical_cost_rub"] for x in evidence), 2) == 742.61,
            "Wrong reviewed wasted-spend total")
    return evidence, report["checked_utc"]

def is_present(scope):
    groups = {g["Id"]: g for g in scope["groups"]}
    return all(negative in phrases(groups[group_id])
               for group_id, _, negative, _ in ROWS)

def verify(before, after, planned, writing):
    v = previous.verify_groups(after, before, planned)
    v["nine_present"] = is_present(after)
    v["all_verified"] = (v["all_expected"] and v["campaign_preserved"]
                         and v["ads_preserved"] and v["keywords_preserved"]
                         and v["nine_present"]
                         and (not writing or writing.get("api_acknowledged") is True))
    return v

def save(journal):
    journal["updated_utc"] = utc()
    atomic_save(OUT, journal)
    subprocess.run(["bash", ".github/scripts/save_data.sh", str(OUT)],
                   check=True, timeout=165)
    print("LEOPARTS_DIRECT_NINE_NEGATIVES",
          json.dumps({k: journal.get(k) for k in
                      ("status", "phrases_added", "api_acknowledged",
                       "all_nine_verified", "error")},
                     ensure_ascii=False), flush=True)

def check_targets(before, evidence):
    group_lookup = {g["Id"]: g for g in before["groups"]}
    require(set(GROUPS).issubset(group_lookup), "Missing reviewed Direct groups")
    out = {}
    already = []
    for gid, name in GROUPS.items():
        group = group_lookup[gid]
        require(group["CampaignId"] == CID and group["Name"] == name,
                "Ad group identity drift: " + str(gid))
        old = phrases(group)
        require(len(old) == len(set(old)), "Duplicated current group negatives")
        wanted = [x for x in evidence if x["group_id"] == gid]
        require(len(wanted) == (4 if gid == 5826171512 else 5),
                "Unapproved group allocation")
        all_manual = [k["Keyword"] for k in before["keywords"]
                      if k["AdGroupId"] == gid
                      and k["Keyword"] != "---autotargeting"]
        for row in wanted:
            negative = row["negative"]
            # Protect all merchant-intent queries, plus *every* active manual
            # keyword in the affected group; quoted negatives require an
            # equal count, while unquoted negatives match subsets.
            conflict = [s for s in previous.PROTECTED + all_manual
                        if (token_count(s) == token_count(negative)
                            if negative.startswith('"')
                            else included(negative, s))]
            require(not conflict, "Potential commercial-keyword collision: "
                    + negative + " -> " + str(conflict[:3]))
            if negative in old:
                already.append({"group_id": gid, "negative": negative})
        additions = [row["negative"] for row in wanted
                     if row["negative"] not in old]
        desired = old + additions
        require(len(set(desired)) == len(desired), "Duplicate new negative")
        require(sum(len(re.sub(r'[\s\+\!\-\"]', '', n)) for n in desired) < 3900,
                "Yandex Direct group minus-phrase character ceiling")
        out[gid] = desired
    updates = [{"Id": gid, "NegativeKeywords": {"Items": values}}
               for gid, values in out.items()]
    changes = [row for row in updates
               if row["NegativeKeywords"]["Items"]
                  != phrases(group_lookup[row["Id"]])]
    return updates, changes, already

def run():
    require(os.environ.get("GITHUB_REF") == "refs/heads/main",
            "Refusing campaign write outside main")
    evidence, audit_time = safe_evidence()
    if OUT.exists():
        prior = json.loads(OUT.read_text(encoding="utf-8"))
        require(prior.get("operation") == "LEOPARTS_DIRECT_NINE_20261208",
                "Other operation's receipt present")
        require(prior.get("baseline") and prior.get("planned_group_updates"),
                "Previous incomplete journal; do not retry blindly")
        fresh = previous.read_scope()
        v = verify(prior["baseline"], fresh,
                   prior["planned_group_updates"], prior)
        prior.update(readback=v, all_nine_verified=v["all_verified"],
                     readback_utc=utc(),
                     status="applied_verified" if v["all_verified"]
                     else "prior_attempt_unverified_do_not_retry")
        save(prior)
        require(v["all_verified"], "Previous Direct write is not verified")
        return
    before = previous.read_scope()
    planned, changes, already = check_targets(before, evidence)
    report = {
        "operation": "LEOPARTS_DIRECT_NINE_20261208",
        "campaign_id": CID,
        "owner_approved": True,
        "approval_text": "исправляй — точечное исключение девяти нецелевых запросов из проверки 8 декабря 2026",
        "audit_time": audit_time,
        "started_utc": utc(),
        "status": "preflight_ready",
        "attempted_write": False,
        "api_acknowledged": False,
        "historical_waste_rub": 742.61,
        "evidence": evidence,
        "baseline": before,
        "planned_group_updates": planned,
        "changes": changes,
        "already_present": already,
        "phrases_added": sum(
            len(p["NegativeKeywords"]["Items"])
            - len(phrases(next(g for g in before["groups"] if g["Id"] == p["Id"])))
            for p in changes),
    }
    require(report["phrases_added"] + len(already) == 9, "Incomplete nine exclusions")
    save(report)
    latest = previous.read_scope()
    require(previous.digest(stable(latest)) == previous.digest(stable(before)),
            "Live Direct settings changed since preflight")
    if changes:
        require(set(GROUPS) == {x["Id"] for x in changes},
                "Unexpected set of changed ad groups")
        params = {"AdGroups": changes}
        require(set(params) == {"AdGroups"} and all(
            set(g) == {"Id", "NegativeKeywords"}
            and set(g["NegativeKeywords"]) == {"Items"} for g in changes),
            "Unapproved advertising fields included")
        report.update(status="write_intent", attempted_write=True)
        save(report)
        writer.UPDATE, writer.SENT = params, False
        try:
            response = writer.api("adgroups", "update", params)
            report["api_result"] = response
            rows = response.get("UpdateResults")
            report["api_acknowledged"] = (isinstance(rows, list)
                and len(rows) == len(changes)
                and {row.get("Id") for row in rows} == set(GROUPS)
                and all(not row.get("Errors") for row in rows))
        except Exception as exc:
            report["write_error"] = type(exc).__name__ + ": " + str(exc)[:350]
    else:
        report["api_acknowledged"] = True
    after = previous.read_scope()
    v = verify(before, after, planned, report)
    report.update(readback=v, all_nine_verified=v["all_verified"],
                  finished_utc=utc(),
                  status="applied_verified" if v["all_verified"]
                  else "readback_unverified_do_not_retry")
    save(report)
    require(v["all_verified"], "Direct group exclusions not fully verified")

if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        # An uncertain write is NEVER automatically repeated.
        if OUT.exists():
            state = json.loads(OUT.read_text(encoding="utf-8"))
            if state.get("status") != "applied_verified":
                state.update(status="blocked_or_unverified",
                             error_type=type(error).__name__,
                             error=str(error)[:380], finished_utc=utc())
                try:
                    save(state)
                except Exception:
                    atomic_save(OUT, state)
        print("DIRECT_NINE_FAILED", type(error).__name__,
              str(error)[:380], file=sys.stderr)
        sys.exit(1)
