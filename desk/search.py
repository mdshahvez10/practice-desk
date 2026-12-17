"""Local extractive search. Matching never runs on another workspace's corpus."""

import json
import math
import re
import secrets
import time
from collections import Counter, OrderedDict
from threading import Lock

VERSION = "extractive-v4"
NO_ANSWER = "Not found in the indexed documents."
STOP = set(
    """a an and are as at be by can could did do does during for from have has how i in into is it its listed
me of on or our please show tell that the their these this to was we what when where which who whom will with
would you your us about give state states different say apply applies applicable under according any also find
document documents file files there all mention mentions regarding per provide if much many reference references
tied linked referred refers relate relates s list present related based please explain tell described""".split()
)
ALIASES = {}
for group in (
    "supply supplied supplier suppliers seller vendor sold distributor provides provided",
    "manufacture manufacturer manufacturers manufactured maker made makes produced",
    "buyer customer billed",
    "gstin gstins",
    "deadline deadlines interval limit timeframe",
    "delay delayed delays late",
    "claim claims remedy remedies filing",
    "dispute disputes",
    "shipment shipments shipping",
    "shoe shoes footwear boots boot",
    "chilled refrigerated cold temperature",
    "agreement contract",
    "notice notices",
    "total payable due",
    "payment pay",
    "quantity qty count",
    "invoice invoices bill bills",
    "date dated",
    "goods stock material materials",
    "day days",
    "note notes",
    "receive received",
    "export exports",
    "mismatch mismatches discrepancy discrepancies reconcile reconciliation difference",
    "handwriting handwritten annotation annotations",
    "amend amends amended amendment amendments adjust adjusts adjusted",
    "credit credits",
):
    words = group.split()
    ALIASES.update(dict.fromkeys(words, words[0]))


def terms(s):
    s = re.sub(r"\bbill(?:ed)?[- ]to(?: party)?\b", "buyer", s, flags=re.I)
    s = re.sub(r"(\w+)-toe\b", r"\1toe", s.lower())
    return {ALIASES.get(w, w) for w in re.findall(r"[a-z0-9]+", s) if w not in STOP}


def merge(lines):
    return [op(line["box"][i] for line in lines) for i, op in enumerate((min, min, max, max))]


def passages(result):
    """Short blocks, not whole pages. Preserve a chapter, subclause and neighbouring lines."""
    for page in result["pages"]:
        lines = page["lines"]
        section = lines[0]["text"] if lines else ""
        sub = ""
        i = 0
        while i < len(lines):
            start = i
            t = lines[i]["text"]
            i += 1
            if lines[start].get("ink") or lines[start]["confidence"] < 0.65:
                continue
            if re.match(r"^\d+\.\s+\D", t):
                section, sub = t, ""
            elif re.match(r"^\d+\.\d+(?:\.\d+)*\s+[A-Za-z]", t) and "|" not in t:
                sub = t
            elif t.count("|") >= 3 and not re.search(r"\d", t):
                sub = t
            elif len(t) > 42 and "|" not in t and ":" not in t[:22]:
                if "|" in sub:
                    sub = ""
                while i < len(lines) and i - start < 6:
                    following = lines[i]
                    nxt = following["text"]
                    if (
                        "|" in nxt
                        or following.get("ink")
                        or following["confidence"] < 0.65
                        or re.match(r"^\d+\.\d+\s+[A-Z]", nxt)
                        or lines[i - 1]["text"].endswith((".", "?", "!"))
                    ):
                        break
                    t += " " + nxt
                    i += 1
            heading = " · ".join(filter(None, [section, sub]))
            context = " ".join(
                line["text"] for line in lines[max(0, start - 1) : min(i + 1, len(lines))]
            )
            yield (
                page["number"],
                heading[:300],
                t[:1800],
                context[:2200],
                json.dumps(merge(lines[start:i])),
                " ".join(sorted(terms(t))),
            )


def facts(result):
    # Preserve first occurrence for each item term as proof of the product association.
    products = {}
    for row in result["items"]:
        for word in terms(row["description"]):
            products.setdefault(word, row["source"])
    # Count tax lines without collapsing repeated invoice numbers across page breaks.
    sections = {}
    for row in result["register"]:
        name = row["values"].get("Section", "All")
        section = sections.setdefault(name, {"rows": 0, "pages": {}})
        section["rows"] += 1
        src = row["source"]
        page = str(src["page"])
        if page not in section["pages"]:
            section["pages"][page] = src.copy()
        else:
            block = section["pages"][page]
            block["box"] = merge([block, src])
            block["anchor"] = block["anchor"].split(" … ")[0] + " … " + src["anchor"]
    return {
        "fields": result["fields"],
        "products": products,
        "sections": sections,
        "annotations": result["annotations"],
        "reconciliation": result["reconciliation"],
        "issues": [w for w in result["warnings"] if w["code"] == "mismatch"],
        "gaps": any(w["code"] == "row" for w in result["warnings"]),
    }


def normalize(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())


class Answer:
    def __init__(self, docs):
        self.docs = docs
        self.lines = []
        self.cites = []
        self.marker = secrets.token_hex(12)

    def cite(self, source, section=None, context=None):
        doc = self.docs[source["document_id"]]
        item = dict(
            **source,
            name=doc["name"],
            section=section or doc["kind"],
            context=context or source["anchor"],
        )
        if item not in self.cites:
            self.cites.append(item)
        return f"{self.marker}{self.cites.index(item)};"

    def finish(self):
        if not self.lines:
            return {"answer": NO_ANSWER, "citations": []}
        # Only reference markers created by cite() are links, even if an upload contains [1].
        answer = re.sub(r"\[(\d+)\]", r"［\1］", "\n".join(self.lines))
        order = []

        def replace(m):
            index = int(m[1])
            if index not in order:
                order.append(index)
            return f"[{order.index(index) + 1}]"

        return {
            "answer": re.sub(self.marker + r"(\d+);", replace, answer),
            "citations": [self.cites[i] for i in order],
        }


ROLE_WORDS = set(
    "supply manufacture buyer gstin registration registered registrant legal name company id belongs belong own number tax vendor".split()
)
META = set(
    "invoice total date currency amount printed price original credit note goods item items value charged".split()
)


def register_answer(out, q, question):
    if not re.search(r"\b(how many|number of|count)\b", question, re.I) or not q & {
        "line",
        "lines",
        "rows",
        "entries",
        "records",
    }:
        return False
    for d in out.docs.values():
        sections = d.get("sections", {})
        names = {name.lower() for name in sections}
        selectors = q - {
            "tax",
            "rows",
            "line",
            "lines",
            "entries",
            "records",
            "register",
            "invoice",
            "number",
            "gst",
            "quantity",
            "section",
            "sections",
            "each",
            "total",
        }
        selectors = {
            "amend" if s in {"amendments", "amended", "amendment"} else "credit" if s == "credits" else s
            for s in selectors
        }
        if not sections or selectors - names:
            continue
        total = 0
        parts = []
        for name, section in sections.items():
            if selectors and name.lower() not in selectors:
                continue
            cites = " ".join(out.cite(s, "Register · " + name) for s in section["pages"].values())
            parts.append(f"{name} — {section['rows']} {cites}")
            total += section["rows"]
        if parts:
            out.lines.append(f"{d['name']} — {total} extracted tax lines.\n" + "\n".join(parts))
    return True


def registration(out, subject, registrations):
    # Never join an invoice to a registration using just an overlapping trade or product term.
    for reg in registrations:
        f = reg["fields"]
        if "registrant" not in f:
            continue
        party = f["registrant"]
        if subject and subject != terms(party["value"]) - ROLE_WORDS:
            continue
        gstin = f.get("registration_gstin")
        proof = out.cite(party["source"], "Registered legal name")
        number = (
            f"{gstin['value']} {out.cite(gstin['source'], 'GST registration')}" if gstin else NO_ANSWER
        )
        out.lines.append(f"Registered entity — {party['value']} {proof}. GSTIN — {number}")


def maker_gstin(out, f, registrations):
    maker = normalize(f.get("manufacturer", {}).get("value", ""))
    if not maker:
        return NO_ANSWER
    candidates = []
    if "manufacturer_gstin" in f:
        v = f["manufacturer_gstin"]
        candidates.append((v["value"], out.cite(v["source"], "Manufacturer GSTIN")))
    for d in registrations:
        reg = d["fields"]
        if normalize(reg.get("registrant", {}).get("value", "")) != maker:
            continue
        if "registration_gstin" in reg:
            v = reg["registration_gstin"]
            ctx = reg["registrant"]["source"]["anchor"] + " · " + v["source"]["anchor"]
            proof = out.cite(v["source"], "GST registration", ctx)
            if reg["registrant"]["source"]["page"] != v["source"]["page"]:
                proof += " " + out.cite(reg["registrant"]["source"], "Registrant")
            candidates.append((v["value"], proof))
    if maker == normalize(f.get("vendor", {}).get("value", "")) and "vendor_gstin" in f:
        v = f["vendor_gstin"]
        candidates.append(
            (
                v["value"],
                out.cite(v["source"], "Same named supplier")
                + " "
                + out.cite(f["vendor"]["source"], "Supplier"),
            )
        )
    if not candidates:
        return NO_ANSWER
    text = ", ".join(f"{num} {proof}" for num, proof in candidates)
    if len({num for num, _ in candidates}) > 1:
        text += ". Multiple identifiers are recorded. Verify the applicable registration."
    return text


def show_review(out, d, ink):
    if ink:
        for note in d.get("annotations", [])[:18]:
            if not re.search(r"[A-Za-z]{2}", re.sub(r"\[.*?\]", "", note["text"])):
                continue
            proof = out.cite(note["source"], "Possible handwriting • verify visually")
            out.lines.append(f"Unverified reading — {note['text']} {proof}")
    else:
        for issue in d.get("issues", []):
            proof = out.cite(issue["source"], "Reconciliation")
            out.lines.append(f"{d['name']} — {issue['message']} {proof}")


def entity_answer(out, q, question):
    if q & {"deadline", "claim", "agreement"}:
        return False
    explicit = q & {"supply", "buyer", "manufacture"}
    if q == {"gstin"} and re.search(r"\b(their|its)\b", question, re.I):
        # A standalone pronoun must not select every vendor in the workspace.
        return True
    invoice_intent = q & {
        "total",
        "amount",
        "currency",
        "original",
        "mismatch",
        "handwriting",
        "subtotal",
        "gstin",
    }
    if not (
        explicit
        or invoice_intent
        or q & {"registrant", "registration", "registered"}
        or "credit" in q
        and "note" in q
        or "invoice" in q
        and q & {"date", "number", "tax"}
    ):
        return False
    documents = list(out.docs.values())
    registrations = [d for d in documents if d["kind"] == "Registration"]
    labels = {"supply": "vendor", "buyer": "buyer", "manufacture": "manufacturer"}
    subjects = (
        q
        - ROLE_WORDS
        - META
        - set(
            "gst showing each purchase purchased safety product products party parties same entity both separately manufacturer's identify mismatch handwriting subtotal due".split()
        )
    )
    if "safety" in q and "shoe" not in q:
        subjects.add("safety")
    if "credit" in q:
        subjects -= {"amend", "against", "issued", "return", "goods", "impact", "affect", "affects"}
    if "handwriting" in q:
        subjects -= {
            "read",
            "written",
            "mark",
            "marks",
            "comment",
            "comments",
            "scan",
            "scanned",
            "review",
            "page",
        }
    if "mismatch" in q:
        subjects -= {
            "between",
            "rows",
            "sum",
            "line",
            "lines",
            "displayed",
            "reported",
            "calculations",
            "with",
        }
    if q & {"registrant", "registered", "registration"} and not explicit:
        registration(out, subjects, registrations)
        return True
    if "gstin" in q and subjects and not explicit:
        registration(out, subjects, registrations)
        if out.lines:
            return True
    if subjects & {
        "ceo",
        "owner",
        "iban",
        "bank",
        "account",
        "phone",
        "email",
        "address",
        "penalty",
        "refund",
        "cost",
        "profit",
        "contact",
    }:
        return False

    # Match every substantive term. A single shared word between two legal names is insufficient.
    records = []
    for d in documents:
        f = d["fields"]
        if d["kind"] not in ("Invoice", "Credit note") and "handwriting" not in q:
            continue
        if "credit" in q and d["kind"] != "Credit note":
            continue
        role_names = {role: terms(f[k]["value"]) - ROLE_WORDS for role, k in labels.items() if k in f}
        identifiers = set().union(
            *(terms(f[k]["value"]) for k in ("invoice_number", "original_invoice") if k in f)
        )
        product_words = set(d["products"])
        coverage = product_words | identifiers | set().union(*role_names.values())
        if "handwriting" in q and d.get("annotations"):
            coverage |= terms(d["kind"])
        overlap = subjects & coverage
        if subjects and not overlap:
            continue
        if (
            "credit" not in q
            and d["kind"] == "Credit note"
            and any(i["kind"] == "Invoice" for i in documents)
        ):
            if not subjects or not subjects.issuperset(
                terms(f.get("invoice_number", {}).get("value", ""))
            ):
                continue
        exact = {role for role, name in role_names.items() if subjects and name and subjects == name}
        score = (
            10 * len(exact)
            + 3 * len(overlap & identifiers)
            + 2 * len(overlap & product_words)
            + len(overlap)
        )
        records.append((score, d, overlap, exact))
    if not records:
        if not subjects and "gstin" in q and not explicit:
            registration(out, subjects, registrations)
        return True
    if any(exact for _, _, _, exact in records):
        records = [r for r in records if r[3]]
    matched = set().union(*(r[2] for r in records))
    multi = bool(re.search(r"\b(?:and|or)\b|,", question, re.I)) and bool(explicit)
    if subjects - matched and not multi:
        return True
    if not multi:
        records = [r for r in records if subjects <= r[2]]
    if not records:
        return True
    records.sort(key=lambda r: -r[0])
    for _, d, covered, exact in records[:12]:
        f, products = d["fields"], d["products"]
        if "handwriting" in q or "mismatch" in q:
            show_review(out, d, "handwriting" in q)
            continue
        roles = set(explicit)
        if "gstin" in q and not roles:
            named = {
                role
                for role, key in labels.items()
                if key in f and subjects and subjects <= terms(f[key]["value"])
            }
            if (
                not exact
                and not named
                and subjects
                and not subjects
                <= (products.keys() | terms(f.get("invoice_number", {}).get("value", "")))
            ):
                continue
            roles = exact or named or {"supply"}
        if exact and roles and not roles & exact and "gstin" in q:
            continue
        details = []

        def field(key, label, fields=f, parts=details):
            value = fields.get(key)
            if value:
                parts.append(f"{label} {value['value']} {out.cite(value['source'], label)}.")
            else:
                parts.append(f"{label} — {NO_ANSWER}")

        for role, label in (
            ("supply", "Supplier"),
            ("buyer", "Bill to"),
            ("manufacture", "Manufacturer"),
        ):
            if role in roles:
                field(labels[role], label)
        if "gstin" in q:
            # Distinguish a single targeted GSTIN from a request for both identifiers.
            target = question.lower().split("gstin")[-1]
            target_roles = terms(target) & roles
            gst_roles = roles
            if "both" not in q and len(target_roles) == 1:
                gst_roles = target_roles
            elif (
                "both" not in q
                and not target_roles
                and "manufacture" in roles
                and re.search(r"manufacturer(?:['’]s)?\s+gstin", question, re.I)
            ):
                gst_roles = {"manufacture"}
            if "supply" in gst_roles:
                field("vendor_gstin", "Supplier GSTIN")
            if "buyer" in gst_roles:
                field("buyer_gstin", "Buyer GSTIN")
            if "manufacture" in gst_roles:
                details.append("Manufacturer GSTIN — " + maker_gstin(out, f, registrations))
        credit = "credit" in q and "note" in q
        if "original" in q or credit:
            field("original_invoice", "Original invoice")
            ref = f.get("original_invoice", {}).get("value")
            for bill in documents:
                bf = bill["fields"]
                if (
                    not ref
                    or bill["kind"] != "Invoice"
                    or bf.get("invoice_number", {}).get("value") != ref
                ):
                    continue
                if not f.get("vendor") or f["vendor"]["value"] != bf.get("vendor", {}).get("value"):
                    continue
                field("invoice_number", "Referenced bill", bf)
                field("total", "Bill total", bf)
            if credit:
                field("total", "Separate credit note amount")
        elif "number" in q and not roles:
            field("invoice_number", "Invoice number")
        if "date" in q:
            field("date", "Invoice date")
        if "tax" in q and "invoice" in q and not roles and "total" not in q:
            field("tax", "Tax")
        if "subtotal" in q:
            field("subtotal", "Subtotal")
        if ("total" in q or "amount" in q) and not credit:
            field("total", "Printed total")
            for issue in d.get("issues", []):
                details.append(f"{issue['message']} {out.cite(issue['source'], 'Reconciliation')}")
        if "currency" in q:
            field("currency", "Currency")
        if not details:
            continue
        product_terms = sorted(covered & products.keys())
        if product_terms and not exact:
            prefix = " / ".join("footwear" if k == "shoe" else k for k in product_terms).capitalize()
            refs = list(dict.fromkeys(out.cite(products[k], "Line item") for k in product_terms))
            prefix += " " + " ".join(refs)
        else:
            prefix = d["name"]
        out.lines.append(prefix + " — " + " ".join(details))
    if len(records) > 12:
        out.lines.append(
            f"Showing 12 of {len(records)} matches. Select a document to narrow the results."
        )
    if subjects - matched and out.lines:
        out.lines.append(", ".join(sorted(subjects - matched)).capitalize() + " — " + NO_ANSWER)
    return True


def evidence(out, q, rows, question):
    docs = out.docs
    candidates = [(row, set(row["terms"].split())) for row in rows]
    hits = Counter(word for _, bag in candidates for word in q & bag)
    weight = {w: 1 + math.log((1 + len(candidates)) / (1 + hits[w])) for w in q}
    timed = "deadline" in q or {"claim", "day"} <= q or {"claim", "long"} <= q
    receipt = not timed and {"claim", "receive"} <= q and "when" in question.lower()
    delay_duration = (
        "delay" in q and not timed and re.search(r"how (long|much)|duration|length of", question, re.I)
    )
    # A shared topic is insufficient when the requested fact is absent.
    absent = {w for w in q if not hits[w]} - {
        "time",
        "rule",
        "rules",
        "period",
        "required",
        "requirement",
        "exact",
        "actual",
        "details",
        "detail",
        "information",
        "located",
        "specific",
        "require",
        "supply",
        "long",
        "happen",
        "happened",
        "request",
        "within",
        "service",
        "schedule",
        "clause",
        "section",
        "mention",
    }
    if absent and not timed:
        return
    ranked = []
    for row, bag in candidates:
        overlap = q & bag
        text = row["text"]
        if not overlap or len(text) < 5:
            continue
        heading = terms(row["section"])
        score = sum(weight[w] for w in overlap) + sum(0.3 * weight[w] for w in (q & heading) - bag)
        score /= 1 + len(bag) / 100
        period = bool(
            re.search(
                r"\b\d+\s*[- ]?(?:calendar[- ]|business[- ])?(?:days?|hours?|weeks?|months?)\b",
                text,
                re.I,
            )
        )
        exception = bool(
            re.search(
                r"\b(?:overrides?|supersedes?|amends?|replaces?|amended|revised|amendment)\b", text, re.I
            )
        )
        referral = bool(
            re.search(
                r"(?:does not|doesn't|without).{0,65}(?:deadline|time limit)|(?:deadline|interval).{0,70}(?:defined|specified) in",
                text,
                re.I,
            )
        )
        if timed:
            if not (period or referral):
                continue
            if period and not referral:
                # A neighboring sentence can mention another type of claim solely to exclude it.
                # Bind each duration to its own sentence or heading.
                sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
                rule_terms = terms(" ".join(s for s in sentences if re.search(r"\d", s))) | heading
                if not (q & {"claim", "invoice", "dispute"}) <= rule_terms:
                    continue
            if not bag & {"claim", "deadline", "within", "filing", "must", "period"}:
                continue
            score += 6 * period + 3 * ("within" in bag)
            if "standard" in q and exception and "temperature" not in q:
                score -= 12
            score += 4 * len((q & bag) - {"claim", "deadline", "notice", "service", "agreement"})
            if "notice" in q and "agreement" not in q and referral:
                score += 14
        elif not (
            len(overlap) >= max(1, math.ceil(0.5 * len(q)))
            and sum(weight[w] for w in overlap) >= 0.43 * sum(weight.values())
        ):
            continue
        if delay_duration and not (period and "delay" in bag and not bag & {"claim", "deadline"}):
            continue
        if receipt and not re.search(r"\b(when|upon|once|deemed|on receipt)\b", text, re.I):
            continue
        if "claim" in q and re.search(r"\bclaim\b", text, re.I):
            score += 3
        ranked.append((score + exception * 1.5, row, bag, period, exception, referral))
    ranked.sort(key=lambda r: -r[0])
    if not ranked:
        return
    if timed:
        specific = q - {
            "shipment",
            "deadline",
            "claim",
            "delay",
            "service",
            "notice",
            "day",
            "agreement",
            "delivery",
            "time",
            "controlled",
            "chain",
            "file",
            "within",
            "after",
            "standard",
            "request",
            "supply",
            "different",
            "schedule",
            "days",
        }
        specific -= {
            "exact",
            "period",
            "rule",
            "long",
            "clause",
            "scheduled",
            "date",
            "rules",
            "must",
            "receive",
        }
        if specific:
            relevant = [r for r in ranked if specific <= r[2] | terms(r[1]["section"])]
            if not relevant:
                return
            topic = q & {"claim", "invoice", "dispute", "shipment"}
            ranked = relevant + [
                r
                for r in ranked
                if r not in relevant
                and ((r[5] and bool(topic & r[2])) or (relevant[0][4] and "standard" in r[2]))
            ]
    best = ranked[0]
    chosen = [best]
    if timed:
        # Include the modifying rule, the referenced default and negative evidence from a notice.
        for test in (
            lambda r: r[3] and not r[4] and best[4] and ("within" in r[2] or "deadline" in r[2]),
            lambda r: r[5] and docs[r[1]["doc"]]["kind"] == "Notice",
            lambda r: r[3] and not r[5] and not any(r[1]["doc"] == item[1]["doc"] for item in chosen),
        ):
            extra = next((r for r in ranked if test(r) and r not in chosen), None)
            if extra:
                chosen.append(extra)
        if not best[4] and not best[5]:
            for r in ranked[1:]:
                if r[3] and not r[5] and r not in chosen and (q & best[2]) <= r[2] and len(chosen) < 4:
                    chosen.append(r)
        periods = {
            n
            for row in chosen
            if row[3] and not row[5]
            for n in re.findall(
                r"\b(\d+)[ -](?:calendar[ -]|business[ -])?(?:days?|hours?|months?|weeks?)\b",
                row[1]["text"],
                re.I,
            )
        }
        if len(periods) > 1:
            if any(r[4] for r in chosen):
                out.lines.append(
                    "The modifying clause changes the earlier period for the cases it covers."
                )
            else:
                out.lines.append(
                    "The sources give different periods. Check their scope before choosing a deadline."
                )
    else:
        for r in ranked[1:]:
            if len(chosen) >= 3:
                break
            if (
                r[0] >= 0.78 * best[0]
                or len(q & best[2]) >= 2
                and (best[4] or r[4])
                and (q & best[2]) <= r[2]
            ) and all(r[1]["text"] != x[1]["text"] for x in chosen):
                chosen.append(r)
        if len(chosen) > 1 and any(r[4] for r in chosen):
            out.lines.append(
                "An amendment is cited alongside the other evidence. Check which terms it replaces."
            )
    for i, (_, r, _bag, _period, exception, referral) in enumerate(chosen):
        src = dict(document_id=r["doc"], page=r["page"], box=json.loads(r["box"]), anchor=r["text"])
        text = r["text"]
        if timed:
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
            text = " ".join(sentences[:3] if referral or exception else sentences[:1])
            if referral:
                label = "Notice"
            elif exception:
                label = "Specific rule"
            elif i and best[4]:
                label = "General rule"
            else:
                label = "Filing period"
        else:
            label = r["section"].split(" · ")[-1]
        out.lines.append(f"{label} — {text} {out.cite(src, r['section'], r['context'])}")


def compute(c, client, doc, question):
    where = "d.client=? AND d.status='ready' AND (? IS NULL OR d.id=?)"
    args = (client, doc, doc)
    docs = {
        d["id"]: dict(id=d["id"], kind=d["kind"], name=d["name"], **json.loads(d["facts"]))
        for d in c.execute("SELECT id,kind,name,facts FROM documents d WHERE " + where, args)
    }
    out = Answer(docs)
    # Split independently answerable invoice questions, keeping comparison questions together.
    question = re.sub(r"(?i)(?<=[?.])\s*cite\b.*$", "", question).strip()
    q = terms(question)
    parts = re.split(r"\?\s+(?=what|who|which|how)", question, flags=re.I)
    if len(parts) > 1 and not q & {"claim", "deadline", "agreement"}:
        prior = set()
        for part in parts[:4]:
            count = len(out.lines)
            part_terms = terms(part)
            if part_terms == {"gstin"} and re.search(r"\b(their|its)\b", part, re.I):
                # Resolve within this message only, and only for an unambiguous party role.
                if len(prior & {"supply", "manufacture", "buyer"}) == 1:
                    part_terms |= prior
            if not entity_answer(out, part_terms, part) or len(out.lines) == count:
                out.lines.append(NO_ANSWER)
                prior = set()
            else:
                prior = part_terms
        # A second part may repeat a cited party and add its identifier.
        out.lines = [
            line for line in out.lines if not any(other.startswith(line + " ") for other in out.lines)
        ]
    elif q and not register_answer(out, q, question) and not entity_answer(out, q, question):
        rows = c.execute(
            "SELECT p.* FROM passages p JOIN documents d ON d.id=p.doc WHERE " + where, args
        )
        evidence(out, q, rows, question)
    for cite in out.cites:
        if cite["context"] != cite["anchor"]:
            continue
        previous = c.execute(
            """SELECT section,context FROM passages
           WHERE doc=? AND page=? AND text=? LIMIT 1""",
            (cite["document_id"], cite["page"], cite["anchor"]),
        ).fetchone()
        if previous:
            cite["context"] = previous["context"]
            if previous["section"] and previous["section"] != cite["anchor"]:
                cite["section"] += " · " + previous["section"]
    return out.finish()


_cache = OrderedDict()
_lock = Lock()


def ask(c, scope, doc, question):
    key = (
        scope["firm"],
        scope["id"],
        scope["revision"],
        doc,
        VERSION,
        " ".join(question.lower().split()),
    )
    now = time.monotonic()
    with _lock:
        if key in _cache and now - _cache[key][0] < 300:
            _cache.move_to_end(key)
            return {**_cache[key][1], "cache": "hit"}
    result = compute(c, scope["id"], doc, question)
    with _lock:
        _cache[key] = (now, result)
        _cache.move_to_end(key)
        while len(_cache) > 128:
            _cache.popitem(last=False)
    return {**result, "cache": "miss"}
