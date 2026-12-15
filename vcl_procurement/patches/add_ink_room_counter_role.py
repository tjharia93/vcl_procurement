"""Ink Room Counter role (15/12/2026): Register and Tick on the Ink Room count page, nothing else.

Runs before model sync so the role exists when the DocType permissions and the Desk page that
name it are synced. Idempotent.
"""
import frappe

ROLE = 'Ink Room Counter'


def execute():
    if frappe.db.exists('Role', ROLE):
        return
    frappe.get_doc(dict(doctype='Role', role_name=ROLE, desk_access=1)).insert(ignore_permissions=True)
