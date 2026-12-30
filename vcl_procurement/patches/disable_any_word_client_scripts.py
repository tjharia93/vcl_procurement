"""Switch off the any-word search Client Scripts made on the site on 30/12/2026.

public/js/item_search.js now does the same on every Desk form. The scripts are disabled, not deleted,
so ticking Enabled brings one back.
"""

import frappe

from vcl_procurement.item_search_core import is_any_word_script


def execute():
    for r in frappe.get_all("Client Script", filters={"enabled": 1, "name": ["like", "%Any-word%"]}, fields=["name", "script"]):
        if is_any_word_script(r.name, r.script):
            doc = frappe.get_doc("Client Script", r.name)
            doc.enabled = 0
            doc.save(ignore_permissions=True)
