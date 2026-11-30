"""Bill Upload Batch link on Purchase Invoice (30/11/2026). Idempotent: ensure_fields skips fields that exist."""

from vcl_procurement.setup_fields import ensure_fields


def execute():
    ensure_fields()
