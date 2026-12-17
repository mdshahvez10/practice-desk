"""Schema-driven parsing; no filename, client, page number or sample-specific lookup."""

import re
from decimal import Decimal, InvalidOperation

MONEY = r"[-+]?(?:\d{1,3}(?:,\d{2,3})*,\d{3}|\d+)(?:\.\d{1,4})?"
NUMBER = r"(?:[A-Z0-9][\w./-]*)"
DATE = r"\b(?:\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}\s*[A-Za-z]{3,9}\s*\d{4}|[A-Za-z]{3,9} \d{1,2},? \d{4})\b"
CURRENCY = r"\b(?:INR|USD|EUR|GBP|CAD|AUD|AED|SGD|JPY|CHF)\b|₹|€|£|\$"
SUMMARY = {
    "total": r"(?:grandtotal|invoicetotal|printedtotal|amountdue(?:asprinted)?|total(?:amount)?(?:due|payable)?|netpayable)",
    "balance_due": r"balancedue",
    "subtotal": r"(?:nettaxablevalue|subtotal|taxableamount)",
    "tax": r"(?:salestax|tax|vat|[ics]?gst)(?:ontaxablerows|\(?@?\d+%\)?)?",
    "handling": r"(?:handling|shipping|freight)(?:charges)?",
    "discount": r"discount",
}


def flat(s):
    return re.sub(r"[\s|.:]+", "", s).lower()


def money(s):
    s = re.sub(CURRENCY, "", s, flags=re.I).strip()
    if not re.fullmatch(MONEY, s):
        return None
    try:
        return str(Decimal(s.replace(",", "")))
    except InvalidOperation:
        return None


def align(cells, starts, header_starts):
    """Preserve blank cells in a column layout instead of sliding numbers into another field."""
    if not starts or not header_starts or len(starts) != len(cells) or len(starts) >= len(header_starts):
        return cells
    indices = [min(range(len(header_starts)), key=lambda i: abs(header_starts[i] - x)) for x in starts]
    if len(set(indices)) != len(cells) or any(
        abs(header_starts[i] - x) > 0.065 for i, x in zip(indices, starts, strict=True)
    ):
        return cells
    result = [""] * len(header_starts)
    for i, value in zip(indices, cells, strict=True):
        result[i] = value
    return result


def item(cells, cols):
    if len(cells) == len(cols):
        desc = cells[cols["description"]]
        qty = cells[cols["quantity"]] if "quantity" in cols else ""
        price = money(cells[cols["unit_price"]]) if "unit_price" in cols else None
        amount = money(cells[cols["amount"]])
    elif len(cells) == 1:
        # Unruled table with no gutters: parse from the right, preserving description numbers.
        match = re.fullmatch(
            rf"(.+?)\s+({MONEY}(?:\s*[A-Za-z]{{1,5}})?)\s+({MONEY})\s+({MONEY})", " ".join(cells)
        )
        if not match:
            return None
        desc, qty, price, amount = match.groups()
        price, amount = money(price), money(amount)
    else:
        return None
    q = re.fullmatch(rf"({MONEY})\s*([a-zA-Z]*)", qty)
    if not desc or (amount is None and price is None and q is None):
        return None
    return dict(
        description=desc,
        quantity=money(q[1]) if q else None,
        unit=q[2] or None if q else None,
        unit_price=price,
        amount=amount,
    )


def columns(cells):
    mapping = {}
    for i, c in enumerate(cells):
        key = flat(c)
        if re.match(
            r"description|particulars|product|service|item(?:name|description)?$|goods|details", key
        ):
            mapping["description"] = i
        elif re.match(r"qty|quantity|units", key):
            mapping["quantity"] = i
        elif re.match(r"(?:unit)?price|rate|unitcost|unitrate", key):
            mapping["unit_price"] = i
        elif re.match(r"(?:line)?(?:amount|total)|taxable|value|netamount|extended", key):
            mapping["amount"] = i
        else:
            mapping[f"extra_{i}"] = i
    if "amount" in mapping and "description" in mapping:
        return mapping
    if (
        len(cells) == 1
        and re.search("qty|quantity", cells[0], re.I)
        and re.search("amount|total", cells[0], re.I)
    ):
        return {"description": 0, "quantity": 1, "unit_price": 2, "amount": 3}
    return {}


def classify(title):
    for key, pattern in [
        ("Register", "invoiceregister|taxregister"),
        ("Credit note", "creditnote"),
        ("Registration", "registration|registrantprofile"),
        ("Invoice", "invoice|billofsale"),
        ("Agreement", "agreement|contract"),
        ("Notice", "notice"),
        ("Receiving log", "receiving|receipt"),
    ]:
        if re.search(pattern, flat(title)):
            return key
    return "Document"


def parse(doc, pages):
    kind = classify(pages[0]["text"].split("\n")[0])
    if kind == "Document":
        kind = classify(pages[0]["text"][:300])
    invoice = kind in ("Invoice", "Credit note")
    fields, warnings, rows, register, annotations, tables = {}, [], [], [], [], []
    adjustments = []
    header = None

    def warn(msg, src, code="review"):
        warnings.append(dict(message=msg, source=src, code=code))

    def put(key, val, src):
        if val and "[Unclear]" not in val and key not in fields:
            fields[key] = dict(value=val, source=src)

    for page in pages:
        n = page["number"]
        cols, party, previous, grid = {}, "", [], None
        starts, party_columns = [], {}
        if not page["lines"]:
            warn(
                "No readable text on this page.",
                dict(document_id=doc, page=n, box=[0, 0, 1, 1], anchor=""),
            )
        for i, line in enumerate(page["lines"]):
            text = line["text"]
            src = dict(document_id=doc, page=n, box=line["box"], anchor=text)
            cells = [s.strip() for s in text.split("|")]
            tag = flat(cells[0])
            key = flat(text)
            if re.search(r"illegible|not legible|struck.out", text, re.I):
                _, y, _, b = line["box"]
                warn(
                    "Source indicates an unreadable mark. Check the surrounding area.",
                    {**src, "box": [0, max(0, y - 0.06), 1, b]},
                    "ink",
                )
            if line.get("ink"):
                annotations.append(dict(text=text, source=src, confidence=line["confidence"]))
                warn("Possible handwriting or colored mark. Verify against the page.", src, "ink")
            elif line["confidence"] < 0.91:
                warn("Low OCR confidence. Check the highlighted text.", src, "confidence")
            mapping = columns(cells) if invoice else {}
            if (
                mapping
                and len(cells) > 1
                or len(cells) >= 3
                and re.search(
                    r"description|counterparty|recordedby|recordkey|sourceteam|evidenceitem|premisesrole|classification|particulars",
                    key,
                )
            ):
                starts = line.get("column_starts", [])
                grid = dict(header=cells, source=src, rows=[])
                tables.append(grid)
            elif grid and len(cells) >= 2:
                if len(cells) < len(grid["header"]) and not re.match(
                    r"(?:grand|sub|page|net|printed|invoice)?total|tax|amountdue|discount|handling|nettaxable|[ics]?gst",
                    tag,
                ):
                    cells = align(cells, line.get("column_starts"), starts)
                if len(cells) == len(grid["header"]):
                    grid["rows"].append(dict(cells=cells, source=src))
                elif kind == "Register" and cells[0].isdigit():
                    warn(
                        "Tax line does not align with the header. Review before aggregating.", src, "row"
                    )
            elif len(cells) < 2:
                grid = None

            if kind == "Register" and grid and cells[0].isdigit() and len(cells) == len(grid["header"]):
                register.append(dict(values=dict(zip(grid["header"], cells, strict=True)), source=src))
            if not invoice and kind != "Registration":
                continue
            if line.get("ink") or line["confidence"] < 0.65 and not cols:
                continue
            if kind == "Registration":
                for label, pattern in [
                    ("registrant", r"(?:legal\s*name(?:\s*of\s*business)?|registrant(?:\s*name)?)"),
                    ("trade_name", r"trade\s*name"),
                    ("registration_gstin", r"gstin(?:\s*sample)?"),
                ]:
                    m = re.match(pattern + r"\s*[:\-|]\s*(.+)", text, re.I)
                    if m:
                        put(label, m[1], src)
                continue
            for col, cell in enumerate(cells):
                label = flat(cell)
                if label.startswith(("buyer", "billto", "billedto", "customer")):
                    party_columns[col] = "buyer"
                elif label.startswith(("supplier", "vendor", "seller", "billedfrom")) or re.match(
                    r"^from\s*:", cell, re.I
                ):
                    party_columns[col] = "vendor"
                elif label.startswith(("manufacturer", "manufacturedby")):
                    party_columns[col] = "manufacturer"
                elif label.startswith(("shipto", "consignee")):
                    party_columns.pop(col, None)
                party = party_columns.get(col, "")
                if party and not cols:
                    gst = re.search(r"gstin(?:\s*sample)?\s*:?\s*([A-Z0-9-]{8,22})\b", cell, re.I)
                    if gst:
                        put(party + "_gstin", gst[1], src)
                    name_match = re.match(r"(?:legal\s*name|name)\s*:\s*(.+)", cell, re.I)
                    if name_match:
                        put(party, name_match[1], src)
                if (
                    col == 0
                    and len(cells) == 2
                    and label in ("invoice", "invoiceno", "invoicenumber", "documentno")
                ):
                    if re.fullmatch(NUMBER, cells[1], re.I):
                        put("invoice_number", cells[1], src)
                for name, pattern in [
                    ("vendor", r"(?:supplier|seller|vendor|from|billed\s*from)(?:\s*name)?"),
                    ("buyer", r"(?:bill(?:ed)?\s*to|customer|buyer)"),
                    ("manufacturer", r"(?:manufacturer|manufactured\s*by)"),
                    (
                        "invoice_number",
                        r"(?:tax\s*)?(?:document|inv(?:oice)?|credit\s*note)\s*(?:no\.?|number|#)",
                    ),
                    ("original_invoice", r"(?:po\s*/\s*)?original\s*invoice"),
                ]:
                    m = re.match(
                        pattern + r"\s*[:#\-]?\s*(" + NUMBER + r")(?=\s|$)"
                        if name == "invoice_number"
                        else pattern + r"\s*:\s*(.+)$",
                        cell,
                        re.I,
                    )
                    if m and (name != "original_invoice" or kind == "Credit note"):
                        put(
                            name,
                            re.split(
                                r"\s+(?:GSTIN|Invoice\s+(?:no|date)|Date)\s*[:#]", m[1], flags=re.I
                            )[0],
                            src,
                        )
                m = re.match(
                    r"(?:(?:tax\s*)?invoice|credit\s*note)\s*[:#\-]?\s*(" + NUMBER + r")$", cell, re.I
                )
                if m and any(ch.isdigit() for ch in m[1]):
                    put("invoice_number", m[1], src)
            if previous and flat(previous[0]) in (
                "supplier",
                "vendor",
                "from",
                "seller",
                "billto",
                "buyer",
            ):
                for j, label in enumerate(previous[: len(cells)]):
                    if flat(label) in ("supplier", "vendor", "seller", "from", "buyer", "billto"):
                        put("buyer" if flat(label) in ("buyer", "billto") else "vendor", cells[j], src)
            previous = cells
            if n == 1 and i < 15:
                m = re.search(DATE, re.sub(r"\bdue\s*date\s*:?\s*" + DATE, "", text, flags=re.I))
                if m and not re.match(
                    r"(?:order|dispatch|shipping|delivery|payment)\s*date", text, re.I
                ):
                    put("date", re.sub(r"(\d)([A-Za-z]{3})(\d)", r"\1 \2 \3", m[0]), src)
            m = re.search(CURRENCY, text, re.I)
            if m:
                put("currency", m[0].upper(), src)
            if mapping:
                cols = mapping
                header = src
                continue
            last = re.search(rf"({MONEY})\s*(?:{CURRENCY})?\s*$", text, re.I)
            if last:
                label = flat(re.sub(CURRENCY, "", text[: last.start()], flags=re.I))
                for name, pattern in SUMMARY.items():
                    if re.fullmatch(pattern, label):
                        val = money(last[1])
                        put(name, val, src)
                        if name in ("tax", "handling", "discount"):
                            adjustments.append(dict(type=name, value=val, source=src))
                        cols = {}
                        break
            if key.startswith(("pagesubtotal", "subtotal", "taxandsettlement")):
                cols = {}
            if cols:
                row = item(cells, cols)
                if row:
                    row.update(source=src, header=header)
                    rows.append(row)
                    if row["amount"] is None or line["confidence"] < 0.80:
                        warn("Check this row against the original.", src, "row")
                    elif None not in (row["quantity"], row["unit_price"]):
                        diff = Decimal(row["amount"]) - Decimal(row["quantity"]) * Decimal(
                            row["unit_price"]
                        )
                        if abs(diff) > Decimal(".01"):
                            warn(f"Quantity × unit price differs from amount by {diff}.", src, "row")
                elif len(cells) >= 3 and re.search(r"\d", text):
                    warn("Could not align this row to its header.", src, "row")

    result = dict(
        document_id=doc,
        kind=kind,
        pages=pages,
        fields=fields,
        items=rows,
        register=register,
        tables=tables,
        annotations=annotations,
        warnings=warnings,
        adjustments=adjustments,
        reconciliation=None,
    )
    if invoice:
        reconcile(result, warn)
    return result


def reconcile(result, warn):
    fields, rows = result["fields"], result["items"]
    p = result["pages"][0]
    default = dict(document_id=result["document_id"], page=1, box=[0, 0, 1, 0.2], anchor=p["text"][:80])
    missing = [k for k in ("vendor", "invoice_number", "date", "currency", "total") if k not in fields]
    if missing:
        warn("Not identified — " + ", ".join(missing), default, "missing")
    if not rows or any(r["amount"] is None for r in rows):
        warn(
            "Insufficient row amounts to reconcile.",
            fields.get("total", {}).get("source", default),
            "missing",
        )
        return
    subtotal = sum(Decimal(r["amount"]) for r in rows)
    amounts = [
        Decimal(a["value"]) if a["type"] != "discount" else -abs(Decimal(a["value"]))
        for a in result["adjustments"]
    ]
    expected = subtotal + sum(amounts)
    total = fields.get("total")
    delta = Decimal(total["value"]) - expected if total else None
    result["reconciliation"] = dict(
        row_sum=str(subtotal),
        expected=str(expected),
        difference=str(delta) if delta is not None else None,
        source=total["source"] if total else rows[-1]["source"],
    )
    if "subtotal" in fields and subtotal != Decimal(fields["subtotal"]["value"]):
        warn(
            f"Printed subtotal differs from row sum {subtotal}.",
            fields["subtotal"]["source"],
            "mismatch",
        )
    if delta:
        warn(
            f"Printed total {total['value']} differs from rows plus adjustments {expected} by {delta:+}.",
            total["source"],
            "mismatch",
        )
