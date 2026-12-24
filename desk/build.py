"""Print the Desk Client Script made from public/js/purchase_checks.js.  python3 desk/build.py > desk/client_script.js

A Client Script belongs to one form, so there are two. `ONLY` limits it to the named users while it is being tried."""
import re
from pathlib import Path

ONLY = ["tanuj.haria@vimit.com"]

src = (Path(__file__).parent.parent / "vcl_procurement/public/js/purchase_checks.js").read_text()
src = re.sub(r'frappe\.xcall\((?:ITAX|QBO) \+ "(\w+)", \{ ?', r'frappe.xcall("vcl_purchase_checks", { action: "\1", ', src)
src = src.replace('{ action: "push", ', '{ action: "push", csrf: frappe.csrf_token, ')
src = src[src.index("(() => {"):]
only = "\tif (!%s.includes(frappe.session.user)) return;\n" % str(ONLY).replace("'", '"') if ONLY else ""
src = src.replace("(() => {\n", "(() => {\n" + only, 1)
print("// iTax and QuickBooks buttons. Made from vcl_procurement/public/js/purchase_checks.js by desk/build.py.\n"
      "// Server side: Server Script \"VCL Purchase Checks\". The app's patch turns both off once it is deployed.\n%s" % src.rstrip())
