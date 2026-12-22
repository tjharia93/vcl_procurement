# Reel Count: Desk-first build (WIP, do not merge yet)

Built live on vimitconverters.frappe.cloud on 22/12/2026 as custom DocTypes plus scripts, at Tanuj's request:
"we build directly on the desk and then we move it to a git hub app".

Live pieces, which are the source of truth until the port is finished:
- Custom DocTypes "Reel Count" and "Reel Count Line" (module Stock)
- Server Script "VCL Reel Count" (API vcl_reel_count). An early copy is in vcl_reel_count_api.py; the live version has since gained optional kg and the weight write-back.
- Server Script "VCL Reel Count Validate" (Before Save)
- Client Script "Reel Count Form"

Before merging, the live custom DocTypes have to be removed or converted. App DocTypes with the same names would clash with them on migrate.
