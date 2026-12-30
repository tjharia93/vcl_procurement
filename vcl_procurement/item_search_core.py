"""Any-word item and label search: the rules, without frappe. Tested in tests/test_item_search.py."""

import re

ERPNEXT_QUERY = "erpnext.controllers.queries.item_query"
BOM_QUERY = "erpnext.manufacturing.doctype.bom.bom.item_query"
# Item fields with any other query (the selling forms) already have their own any-word search.
QUERIES = (None, ERPNEXT_QUERY, BOM_QUERY)

MAX_WORDS = 6
LABEL_LIMIT = 15

# The live forms' scripts, switched off by patches/disable_any_word_client_scripts once this app does the work.
SCRIPT_SUFFIXES = (" Any-word Item Search", " Any-word Search")
SCRIPT_MARKERS = ("vcl_item_search", "vcl_stores_search")


def words_of(text):
    """The words typed. A dash, underscore, % or space all separate words."""
    return re.sub(r"[-_%\s]+", " ", text or "").split()[:MAX_WORDS]


def match_sql(columns, words):
    """(condition, values): every word appears somewhere in the columns, in any order.

    `columns` is written in our code, never typed by a user. The words only travel as values."""
    hay = "replace(replace(concat_ws(' ', %s), '-', ' '), '_', ' ')" % columns
    return " and ".join([hay + " like %s"] * len(words)), ["%" + w + "%" for w in words]


def merge(first, found, allowed, limit):
    """ERPNext's own rows first, then the any-word rows not already there."""
    out = list(first)
    seen = {r["value"] for r in out}
    allowed = set(allowed)
    for r in found:
        if len(out) >= limit:
            break
        if r["value"] in allowed and r["value"] not in seen:
            seen.add(r["value"])
            out.append(r)
    return out


def rank_labels(groups, words, limit=LABEL_LIMIT):
    """(rows, more). One row per code. A typed number that ends a label comes first, then labels
    before plain items, then what is in stock."""
    rows, seen = [], set()
    for group in groups:
        for r in group:
            if r["code"] not in seen:
                seen.add(r["code"])
                rows.append(r)
    number = words[0] if len(words) == 1 and words[0].isdigit() else None
    rows.sort(key=lambda r: (
        0 if number and r["code"].endswith(number) else 1,
        1 if r["is_item"] else 0,
        0 if (r.get("qty") or 0) > 0 else 1,
        r["code"],
    ))
    return rows[:limit], 1 if len(rows) > limit else 0


def is_any_word_script(name, script):
    """Only the scripts made for this on 30/12/2026, never another script with a similar name."""
    return (name or "").endswith(SCRIPT_SUFFIXES) and any(m in (script or "") for m in SCRIPT_MARKERS)
