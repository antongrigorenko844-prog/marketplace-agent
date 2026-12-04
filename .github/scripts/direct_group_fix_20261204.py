"""Apply the selected group negatives to the owner's DQ200 search campaign."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import direct_two_groups_parts_negatives_20261122 as direct


CAMPAIGN = 716316525
COMMERCIAL = [
    "гидроаккумулятор мехатроник дсг7 усиленный",
    "гидроаккумулятор мехатроник дсг 7 усиленный",
    "гидроаккумулятор мехатроника dq200 купить",
    "мехатроник dq200 купить",
    "мехатроник dq200 без платы купить",
    "мехатроник dq200 с платой купить",
    "плата мехатроника dq200 купить",
    "ремкомплект мехатроника dq200",
    "гидроплита мехатроника dq200 купить",
    "шток мехатроника dq200 купить",
] + ["купить плату мехатроника 0am927769" + letter for letter in "defgk"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def words(text):
    return sorted(re.findall(r"[а-яa-z0-9]+", text.lower().replace("ё", "е")))


STOPWORDS = set("и или a а с со в во на для за от из не как к по у о об чем что это ли".split())


def roots(tokens):
    """Conservative lexical guard for common Russian inflections."""
    result = []
    for token in tokens:
        if len(token) > 4 and re.fullmatch(r"[а-я]+", token):
            stripped = re.sub(r"(иями|ями|ами|ого|его|ому|ему|ыми|ими|ий|ый|ой|ые|ие|ых|их|ей|"
                              r"ов|ев|ам|ям|ах|ях|ом|ем|ая|яя|ое|ее|ую|юю|а|я|у|ю|ы|и|е|о|ь)$", "", token)
            if len(stripped) >= 3:
                token = stripped
        result.append(token)
    return Counter(result)


def negatives(group):
    return (group.get("NegativeKeywords") or {}).get("Items") or []


def read_groups():
    rows = direct.api("adgroups", "get", direct.GG)["AdGroups"]
    require(rows and all(row["CampaignId"] == CAMPAIGN for row in rows), "Unexpected group campaign")
    groups = {row["Id"]: row for row in rows}
    require(len(groups) == len(rows), "Duplicate group ID")
    return groups


def read_campaign():
    rows = direct.api("campaigns", "get", direct.CG)["Campaigns"]
    require(len(rows) == 1 and rows[0]["Id"] == CAMPAIGN, "Unexpected campaign")
    return rows[0]


def select(plan, groups, keywords):
    require(plan["campaign_id"] == CAMPAIGN and isinstance(plan["groups"], list)
            and bool(plan["groups"]), "Missing campaign or group scope")
    protected_queries = plan.get("protected_queries", [])
    require(isinstance(protected_queries, list) and all(isinstance(query, str) for query in protected_queries),
            "Invalid protected queries")
    protected = COMMERCIAL + protected_queries
    desired, updates = {}, []
    for item in plan["groups"]:
        gid = item["group_id"]
        require(type(gid) is int and gid in groups and gid not in desired, f"Invalid group {gid}")
        before, phrases = item["expected_before"], item["phrases"]
        require(isinstance(before, list) and all(isinstance(x, str) for x in before)
                and len(before) == len(set(before)), f"Invalid group baseline {gid}")
        require(isinstance(phrases, list) and phrases, f"No selected phrases for {gid}")
        manual = [re.sub(r"(?<!\S)-\S+", "", row["Keyword"]) for row in keywords
                  if row["AdGroupId"] == gid and row["Keyword"] != "---autotargeting"]
        comparisons = [roots(words(q)) for q in protected + manual]
        seen = {(q.startswith('"'), tuple(words(q))) for q in before}
        for phrase in phrases:
            require(isinstance(phrase, str) and phrase and phrase.strip() == phrase, f"Invalid phrase in {gid}")
            quoted = phrase[0] == phrase[-1] == '"'
            term = phrase[1:-1] if quoted else phrase
            require(bool(re.fullmatch(r'[а-яА-ЯёЁa-zA-Z0-9+!\s-]+', term))
                    and not re.search(r'(^|\s)-|[\r\n\t]', term), f"Invalid phrase syntax in {gid}")
            parts = words(term)
            require((1 if quoted else 4) <= len(parts) <= 7, f"Word count outside scope in {gid}")
            signature = quoted, tuple(parts)
            important = [word for word in parts if word not in STOPWORDS]
            require(quoted or len(important) >= 2, f"Broad exclusion lacks meaningful terms in {gid}")
            tokens = roots(parts if quoted else important)
            overlap = any(tokens == query if quoted else tokens <= query for query in comparisons)
            require(not overlap and signature not in seen,
                    f"Overlapping, duplicate or invalid phrase in {gid}: {phrase}")
            seen.add(signature)
        target = before + phrases
        require(sum(len(re.sub(r"\s+", "", x)) for x in target) <= 4096,
                f"Group negative character limit {gid}")
        desired[gid] = target
        actual = negatives(groups[gid])
        if sorted(actual) == sorted(target):
            continue
        require(sorted(actual) == sorted(before), f"Group negatives drifted for {gid}")
        updates.append({"Id": gid, "NegativeKeywords": {"Items": list(actual) + phrases}})
    return desired, updates


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def persist(path, journal):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(journal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def execute(plan, journal, path, apply):
    campaign = read_campaign()
    groups = read_groups()
    keywords = direct.api("keywords", "get", direct.KG)["Keywords"]
    require(keywords and all(k["CampaignId"] == CAMPAIGN and k["AdGroupId"] in groups for k in keywords),
            "Keyword scope mismatch")
    desired, updates = select(plan, groups, keywords)
    journal.update({"status": "planned", "before": {gid: negatives(g) for gid, g in groups.items()},
                    "desired": desired, "pending_group_ids": [row["Id"] for row in updates],
                    "groups_checked": len(groups), "keywords_checked": len(keywords)})
    persist(path, journal)
    if not updates:
        journal["status"] = "already_applied_verified"
    elif not apply:
        journal["status"] = "ready"
    else:
        request = {"AdGroups": updates}
        direct.UPDATE = request
        journal.update({"status": "update_started", "attempts": 1, "update_started_at": timestamp()})
        persist(path, journal)
        response_error = None
        try:
            result = direct.api("adgroups", "update", request)["UpdateResults"]
            journal["update_results"] = result
            require(len(result) == len(updates) and {r.get("Id") for r in result} == {r["Id"] for r in updates}
                    and all(not r.get("Errors") for r in result), "Direct returned incomplete or failed updates")
        except (KeyError, RuntimeError, ValueError) as error:
            response_error = str(error)
            journal["update_error"] = response_error
        after = read_groups()
        journal["after"] = {gid: negatives(g) for gid, g in after.items()}
        expected = {gid: desired.get(gid, negatives(g)) for gid, g in groups.items()}
        require(set(after) == set(groups) and all(sorted(negatives(after[gid])) == sorted(items)
                                                  for gid, items in expected.items()), "Group readback differs")
        require(sorted(negatives(read_campaign())) == sorted(negatives(campaign)),
                "Campaign negatives changed concurrently")
        journal["status"] = "verified_after_uncertain_response" if response_error else "applied_verified"


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("selections", type=Path)
    args.add_argument("journal", type=Path)
    args.add_argument("--apply", action="store_true")
    opts = args.parse_args()
    raw = opts.selections.read_bytes()
    journal = {"campaign_id": CAMPAIGN, "selections_sha256": hashlib.sha256(raw).hexdigest(),
               "started_at": timestamp(), "mode": "apply" if opts.apply else "check", "attempts": 0}
    try:
        execute(json.loads(raw), journal, opts.journal, opts.apply)
    except (OSError, TypeError, KeyError, RuntimeError, ValueError) as error:
        journal.update({"status": "failed", "error": str(error)})
    journal["completed_at"] = timestamp()
    persist(opts.journal, journal)
    print(json.dumps({key: journal[key] for key in ("campaign_id", "status", "attempts")}))
    return int(journal["status"] == "failed")


if __name__ == "__main__":
    sys.exit(main())
