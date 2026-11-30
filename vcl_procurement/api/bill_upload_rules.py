"""Bill Upload: reading rows pasted from Excel. Pure Python, tested without a bench."""

import re
from datetime import datetime

CREDIT = "Credit Note"


def cstr(v):
    return "" if v is None else str(v)


HEADERS = {
    "post": ["post", "post?", "post ?", "upload", "include"],
    "entry_type": ["type", "entry type", "transaction type", "bill/credit", "doc type"],
    "posting_date": ["posting date", "bill date", "date", "invoice date", "txn date", "transaction date"],
    "due_date": ["due date", "due"],
    "bill_no": ["supplier bill no", "bill no", "bill no.", "bill number", "ref no", "ref no.", "reference",
                "invoice no", "invoice number", "supplier invoice", "doc number", "credit note no"],
    "supplier": ["supplier", "vendor", "payee", "supplier name", "vendor name"],
    "item_code": ["item", "item code", "product", "product/service", "service", "productservice"],
    "description": ["description", "memo", "line description", "narration"],
    "qty": ["qty", "quantity"],
    "rate": ["rate", "unit price", "price", "amount", "line amount", "total", "amount (kes)"],
    "expense_account": ["expense account", "account", "category", "gl account", "expense"],
    "cost_center": ["cost center", "cost centre", "class", "location", "department"],
    "currency": ["currency", "ccy"],
}


def norm(s):
    return re.sub(r"\s+", " ", cstr(s).replace("\xa0", " ")).strip()


def key(s):
    return norm(s).lower()


def number(s):
    s = cstr(s).replace(",", "").replace("KES", "").replace("KSh", "").strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    try:
        v = float(s.strip("()"))
    except ValueError:
        return None
    return -v if neg else v


def parse_date(s):
    s = cstr(s).strip()
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d/%m/%y",
                "%d %B %Y", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None




YES = ("yes", "y", "true", "1", "x", "\u2713", "\u2714")


def map_columns(header_line):
    """{field: column index} from the pasted header row. Each column is used once, first match wins."""
    header = [key(h) for h in header_line.split("\t")]
    col = {}
    for field, names in HEADERS.items():
        for name in names:                      # aliases in order of preference: "Rate" beats "Amount"
            if name in header and header.index(name) not in col.values():
                col[field] = header.index(name)
                break
    return col


def split_lines(text):
    return [l for l in cstr(text).replace("\r\n", "\n").replace("\r", "\n").split("\n") if l.strip()]


def parse_line(cells, col):
    """One pasted line -> (row dict with raw names still unresolved, notes). Credit notes come out positive."""
    get = lambda f: norm(cells[col[f]]) if f in col and col[f] < len(cells) else ""
    notes = []
    row = {"description": get("description"), "bill_no": get("bill_no")}
    amount = number(get("rate"))
    qty = number(get("qty")) or 1
    etype = get("entry_type").lower()
    credit = "credit" in etype or "return" in etype or (amount is not None and amount < 0)
    row["entry_type"] = CREDIT if credit else "Bill"
    row["qty"] = abs(qty)
    row["rate"] = abs(amount or 0)
    if amount is None:
        notes.append("no amount")
    post = get("post").lower()
    row["post"] = 1 if ("post" not in col or post in YES) else 0
    for f in ("posting_date", "due_date"):
        raw = get(f)
        d = parse_date(raw)
        if raw and not d:
            notes.append(f"date '{raw}' not understood")
        row[f] = d
    if not row["posting_date"]:
        notes.append("no posting date")
    raw = {f: get(f) for f in ("supplier", "item_code", "expense_account", "cost_center", "currency")}
    return row, raw, notes


def account_candidates(text):
    """Ways a pasted account may be written: as is, its leading number, or the last part of a QBO path."""
    k = key(text)
    out = [k]
    m = re.match(r"^([\d.]+)\s*[-:]?\s*(.*)$", k)
    if m:
        out.append(m.group(1))
    if ":" in k:
        out.append(k.split(":")[-1].strip())
    return out
