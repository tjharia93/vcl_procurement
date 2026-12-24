"""Two Purchase Invoice fields for the iTax check (custom_itax_result, custom_itax_checked_on). Idempotent."""

from vcl_procurement.setup_fields import ensure_fields


def execute():
    ensure_fields()
