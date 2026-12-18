"""Ink Issuer role (18/12/2026): Issue and Move on the Ink scan page. Peter (and Gloria once she
has a user) get it; operators keep Stock User and can only Mark empty.

Runs before model sync so the role exists when the DocType permissions and the Desk page that
name it are synced. Idempotent.
"""
import frappe

ROLE = 'Ink Issuer'


def execute():
    if frappe.db.exists('Role', ROLE):
        return
    frappe.get_doc(dict(doctype='Role', role_name=ROLE, desk_access=1)).insert(ignore_permissions=True)
