"""Any-word search for Item fields and for the stores scan box. Read only.

`item_link` answers what `frappe.desk.search.search_link` answers for an Item field, and adds the items
that hold every typed word in any order. The matches go back through ERPNext's own search, so the form's
filters and the user's permissions still decide what is shown.

`stores_labels` finds labels from part of a number, a supplier reel number or any words of the item.
Called by public/js/item_search.js.
"""

import json

import frappe
from frappe.desk.search import search_link
from frappe.utils import cint, sbool

from vcl_procurement import item_search_core as core

# The same access as the site's Server Script "VCL Stores", which the two stores forms call.
STORES_ROLES = {"VCL CRM Sponsor"}

ITEM_COLUMNS = "name, item_name, item_group, description"

# table, the row it gives, the columns searched, an extra condition. Every row has the same keys.
LABEL_SOURCES = (
    ("`tabBatch` t",
     "t.name as code, t.item as item_code, t.item_name, t.batch_qty as qty, t.stock_uom as uom, '' as warehouse, '' as note",
     "t.name, t.item, t.item_name, t.custom_supplier_reel_no, t.custom_reel_mill, t.custom_reel_country",
     "t.disabled = 0"),
    ("`tabReel Intake` t left join `tabItem` i on i.name = t.item_code",
     "t.name as code, t.item_code, i.item_name, 0 as qty, '' as uom, t.warehouse, t.status as note",
     "t.name, t.item_code, i.item_name, t.supplier_reel_no", ""),
    ("`tabPhysical Stock Unit` t left join `tabItem` i on i.name = t.item_code",
     "t.name as code, t.item_code, ifnull(i.item_name, t.material) as item_name, 0 as qty, '' as uom, t.warehouse, t.status as note",
     "t.name, t.item_code, i.item_name, t.material, t.supplier_lot", ""),
    ("`tabStock Container` t",
     "t.name as code, t.item_code, t.item_name, t.received_qty as qty, t.stock_uom as uom, t.warehouse, t.status as note",
     "t.name, t.item_code, t.item_name, t.supplier_lot", ""),
    ("`tabStock Bundle` t",
     "t.name as code, '' as item_code, concat(t.material, ' ', t.width_mm, ' x ', t.length_mm, ' mm ', t.gsm, ' gsm ', t.colour) as item_name, "
     "0 as qty, '' as uom, t.intended_warehouse as warehouse, t.status as note",
     "t.name, t.material, t.width_mm, t.length_mm, t.gsm, t.colour", ""),
)
LABEL_DOCTYPES = ("Batch", "Reel Intake", "Physical Stock Unit", "Stock Container", "Stock Bundle", "Item")


@frappe.whitelist()
def item_link(doctype="Item", txt="", query=None, filters=None, page_length=10, searchfield=None,
              reference_doctype=None, ignore_user_permissions=False, link_fieldname=None, **kwargs):
    query = query or None
    if doctype != "Item" or query not in core.QUERIES:
        frappe.throw("This field has its own search.")
    txt = (txt or "").strip()
    limit = min(cint(page_length) or 10, 50)
    if isinstance(filters, str):
        filters = json.loads(filters) if filters.strip() else {}
    filters = filters or {}

    def ask(text, flt):
        return search_link("Item", text, query=query, filters=flt, page_length=limit, searchfield=searchfield or None,
                           reference_doctype=reference_doctype or None,
                           ignore_user_permissions=bool(sbool(ignore_user_permissions)),
                           link_fieldname=link_fieldname or None) or []

    first = list(ask(txt, filters))
    words = core.words_of(txt)
    if not words or len(first) >= limit or (isinstance(filters, dict) and "name" in filters):
        return first
    condition, values = core.match_sql(ITEM_COLUMNS, words)
    codes = [r[0] for r in frappe.db.sql(
        "select name from `tabItem` where disabled = 0 and " + condition + " order by name limit 500", tuple(values))]
    if not codes:
        return first
    if query == core.BOM_QUERY:
        # The BOM search ignores a filter on the code, so ask it about each item in turn.
        found = [r for c in codes[:limit] for r in ask(c, filters) if r["value"] == c]
    elif isinstance(filters, dict):
        found = ask("", dict(filters, name=["in", codes]))
    else:
        found = ask("", list(filters) + [["Item", "name", "in", codes]])
    return core.merge(first, found, codes, limit)


def _find(table, select, columns, extra, words):
    condition, values = core.match_sql(columns, words)
    return frappe.db.sql(
        "select " + select + " from " + table + " where " + (extra + " and " if extra else "") + condition
        + " order by (t.name like %s) desc, qty > 0 desc, t.name limit 40",
        tuple(values + ["%" + words[-1]]), as_dict=True)


def _where_batch_is(batch):
    row = frappe.db.sql("""select sbe.warehouse, sum(sbe.qty) q from `tabSerial and Batch Entry` sbe
        join `tabSerial and Batch Bundle` sbb on sbb.name = sbe.parent
        where sbe.batch_no = %s and sbb.docstatus = 1 and sbb.is_cancelled = 0
        group by sbe.warehouse having q > 0.0005 order by q desc limit 1""", (batch,))
    return row[0][0] if row else ""


@frappe.whitelist()
def stores_labels(txt="", for_issue=0):
    """{exact, rows, more}. `exact` = the text is itself a label or an item code."""
    if not STORES_ROLES & set(frappe.get_roles()):
        frappe.throw("The stores test forms are not open to you yet.", frappe.PermissionError)
    txt = (txt or "").strip()
    exact = 1 if txt and any(frappe.db.exists(dt, txt) for dt in LABEL_DOCTYPES) else 0
    words = core.words_of(txt)
    if len("".join(words)) < 2:
        return {"exact": exact, "rows": [], "more": 0}
    groups = []
    for table, select, columns, extra in LABEL_SOURCES:
        rows = _find(table, select, columns, extra, words)
        for r in rows:
            r["is_item"] = 0
        groups.append(rows)
    # An item kept by reel or bundle is issued by its label, so it is not offered on Stores Issue.
    items = _find("`tabItem` t",
                  "t.name as code, t.name as item_code, t.item_name, 0 as qty, t.stock_uom as uom, '' as warehouse, '' as note",
                  "t.name, t.item_name",
                  "t.disabled = 0 and t.is_stock_item = 1" + (" and t.has_batch_no = 0" if cint(for_issue) else ""), words)
    for r in items:
        r["is_item"] = 1
    rows, more = core.rank_labels(groups + [items], words)
    for r in rows:
        if not r["is_item"] and not r["warehouse"]:
            r["warehouse"] = _where_batch_is(r["code"])
    return {"exact": exact, "rows": rows, "more": more}
