"""True Prodigy packets: Tarrant, Denton, Montgomery, Rockwall, Travis.

"Subject | Comp 1 | ... | Comp 5" tables. Some packets draw them as shapes with no text
layer; those pages are read with OCR, and any comp that does not add up is read again at
other sizes. Travis adds the sales of the market area with their ratio statistics
(sales_list and sales_ratio_statistics).
"""
import json
import re
import statistics

from shared.ocr import SCALES
from shared.packet import as_comparison, empty_fields
from shared.text import number, numbers, page_items, snake

ID_ROWS = {"prop_id", "school_dist", "market_area", "abs_subdv", "state_code"}

# A "line" is a list of (x, word). "tol" is how far left of a column header a word
# may start and still belong to that column, in the same units as x.
TEXT_TOL, OCR_TOL = 2.0, 0.008


def text_lines(layout_text):
    lines = []
    for raw in layout_text.splitlines():
        words = [(m.start(), m.group()) for m in re.finditer(r"\S+", raw)]
        if words:
            lines.append(words)
    return lines


def ocr_lines(words):
    rows = []
    for x, y, word in sorted(words, key=lambda w: w[1]):
        if rows and y - rows[-1][0] < 0.005:
            rows[-1][1].append((x, word))
        else:
            rows.append((y, [(x, word)]))
    return [sorted(row) for _, row in rows]


def joined(line):
    return " ".join(w for _, w in line)


def exact_addresses(page):
    """{column: address} by position on the page. An address as wide as its column touches the
    next one, and the lines of plain text can no longer tell the two apart."""
    _, items = page_items(page)
    label = next(((x, y) for x, y, text in items if text == "Situs Address"), None)
    heads = sorted((x, "subject" if text == "Subject" else "comp_" + text.split()[1])
                   for x, _, text in items if re.fullmatch(r"Subject|Comp \d+", text))
    if not label or not heads:
        return {}
    found = {name: [] for _, name in heads}
    for x, y, text in sorted(items, key=lambda i: (-round(i[1]), i[0])):
        column = [name for at, name in heads if at <= x + 2]
        if column and abs(y - label[1]) < 12:  # rows are 20 apart
            found[column[-1]].append(text)
    return {name: " ".join(texts) for name, texts in found.items()}


def parse_grid(lines, tol, carried=None):
    """Parse a 'Subject | Comp 1 | ... | Comp 5' table. Returns None if the page has none.

    carried is the column layout of the page before: a long table continues onto a
    page with no header row.
    """
    for start, line in enumerate(lines):
        words = [w for _, w in line]
        if "Subject" in words and "Comp" in words:
            break
        if words.count("Comp") > 1 and any(joined(l).startswith("Prop ID") for l in lines[start + 1:start + 2]):
            break  # OCR can miss the word "Subject"
    else:
        if not (carried and any(joined(l).startswith("Ind Value") for l in lines)):
            return None
        start, line = -1, []
    names, xs = [], []
    if start < 0:
        names, xs = carried
    for i, (x, word) in enumerate(line):
        if word == "Subject":
            names.append("subject")
            xs.append(x)
        elif word == "Comp" and i + 1 < len(line):
            names.append("comp_" + re.sub(r"\D", "", line[i + 1][1]))
            xs.append(x)

    if start >= 0 and "subject" not in names:
        first_id = [x for x, word in lines[start + 1] if word not in ("Prop", "ID")][0]
        names.insert(0, "subject")
        xs.insert(0, first_id)

    rows, summary_at = [], None  # rows: [label, {column: [words]}]
    for n in range(start + 1, len(lines)):
        if joined(lines[n]).startswith("Summary of"):
            summary_at = n
            break
        label, cells = [], {}
        for x, word in lines[n]:
            column = -1
            for i, cx in enumerate(xs):
                if x >= cx - tol:
                    column = i
            if column < 0:
                label.append(word)
            else:
                cells.setdefault(names[column], []).append(word)
        rows.append([snake(" ".join(label)), cells])

    # "Net Adj" always sits between "Land Value" and "Ind Value"; OCR sometimes
    # misreads those two labels. check_comps still has to agree with the result.
    for i, (label, _) in enumerate(rows):
        if label == "net_adj":
            for j, name in ((i - 1, "land_value"), (i + 1, "ind_value")):
                if 0 <= j < len(rows) and rows[j][0] and any("$" in w for c in rows[j][1].values() for w in c):
                    rows[j][0] = name

    columns = {name: {} for name in names}
    address = {name: [] for name in names}
    current, after_id, in_address = None, False, False
    for label, cells in rows:
        # The address wraps over two lines, above and/or below its label.
        if after_id and label in ("", "situs_address"):
            in_address = True
            for name, words in cells.items():
                address[name] += words
            continue
        after_id = label == "prop_id"
        current = label or current
        if not current:
            continue
        for name, words in cells.items():
            words = [part for w in words for part in re.split(r"(?<=\d)(?=\$-?\d)", w)]  # "$1,815,000$-1,315,000"
            if current == "market_area":  # e.g. 4T0O3F: the middle three are digits
                words = [re.sub(r"(?<=^\d[A-Z])[0-9O]{3}(?=[A-Z]$)", lambda m: m[0].replace("O", "0"), w)
                         for w in words]
            money = re.fullmatch(r"\$-?[\d,]+", words[-1])
            if len(words) > 1 and money:
                value = {"value": " ".join(words[:-1]), "adj": number(words[-1])}
                if current not in ID_ROWS:
                    value["value"] = number(value["value"])
            else:
                value = " ".join(words)
                if current not in ID_ROWS:
                    value = number(value)
            if label:
                columns[name][current] = value
            else:  # unlabeled line under "Detail & Adj" / "Segments & Adj"
                columns[name].setdefault(current + "_items", []).append(value)
    if in_address:
        for name in names:
            if address[name]:
                columns[name]["situs_address"] = " ".join(address[name])

    summary = parse_summary(lines[summary_at:]) if summary_at is not None else {}
    return columns, summary, (names, xs)


def parse_summary(lines):
    """The table under "Summary of ... Indicated Values"; lines[0] is that heading."""
    summary = {}
    header = " ".join(joined(l) for l in lines[1:3])
    keys = ["value", "value_per_sqft", "sqft", "lot_sqft"]
    if "Value / Sqft" not in header:
        keys.remove("value_per_sqft")
    for l in lines[1:]:
        words = [w for _, w in l]
        if words[0] in ("Average", "Median") and len(words) - 1 == len(keys):
            summary[words[0].lower()] = dict(zip(keys, map(number, words[1:])))
        elif words[0] in ("Average", "Median") and len(words) > 1 and words[1].startswith("$"):
            summary[words[0].lower()] = {"value": number(words[1])}  # no size printed, e.g. for land
        elif words[:2] == ["Weighted", "Mean"]:  # Rockwall's conclusion for sales
            summary["weighted_mean"] = dict(zip(("value", "value_per_sqft"), map(number, words[2:])))
    return summary


def check_comps(kind, columns):
    """Base value + adjustments should equal the printed indicated value."""
    problems = []
    for name, col in columns.items():
        if name == "subject" or "ind_value" not in col and any(k.startswith("indicated") for k in col):
            continue
        if kind == "sales":
            base = col.get("adj_sale_prc", col.get("adj_sale_price", col.get("sale_price")))
        else:
            base = col.get("market_value")
        indicated = col.get("ind_value")
        net = col.get("net_adj")
        if net is None:
            net = 0
            for label, value in col.items():
                if isinstance(value, dict):
                    net += value["adj"]
                elif label in ("detail_and_adj", "segments_and_adj") and isinstance(value, int):
                    net += value
        if not all(isinstance(v, int) for v in (base, net, indicated)):
            problems.append((name, f"{kind} {name}: could not check (base={base}, net={net}, ind={indicated})"))
        elif abs(base + net - indicated) > 2:
            problems.append((name, f"{kind} {name}: {base} + {net} != {indicated}"))
    return problems


def check_median(kind, columns, summary):
    """The printed median should be the comps' median; if not, a comp was missed or misread."""
    values = [c.get("ind_value", c.get("indicated_value")) for name, c in columns.items() if name != "subject"]
    printed = summary.get("median", {}).get("value")
    if numbers(printed, *values) and values and abs(statistics.median(values) - printed) > 1.01:
        return [f"{kind}: the median of the {len(values)} comps is {statistics.median(values):g}, "
                f"the packet prints {printed}"]
    return []


def read_grids(pages):
    """Set each page's type and collect the comp tables: {kind: [columns, summary]}."""
    grids = {"sales": [{}, {}], "equity": [{}, {}]}
    carried = None  # (kind, column layout) of the previous page, if it was a comp table
    for p in pages:
        p["type"] = page_type(p["text"])
        land = parse_land_grid(p["text"])
        if land:
            kind = "equity" if p["type"] == "equity_grid" else "sales"
            for column, values in land[0].items():
                grids[kind][0].setdefault(column, {}).update(values)
            grids[kind][1].update(land[1])
            continue
        grid = parse_grid(p["lines"], p["tol"], carried and p["type"] == "other" and carried[1])
        previous, carried = carried, None
        if grid:
            columns, summary, layout = grid
            for name, address in p["addresses"].items():
                if name in columns:
                    columns[name].pop("situs_address_items", None)
                    columns[name].pop("situs_address", None)
                    if address:
                        columns[name]["situs_address"] = address
            sale_rows = any(k.startswith(("sale_", "adj_sale")) for c in columns.values() for k in c)
            kind = "sales" if sale_rows else "equity"
            if previous and layout == previous[1] and p["type"] == "other":
                kind = previous[0]
            carried = (kind, layout)
            p["type"] = kind + "_grid"
            for column, values in columns.items():
                grids[kind][0].setdefault(column, {}).update(values)
            grids[kind][1].update(summary)
            continue
        for n, line in enumerate(p["lines"]):  # the summary can fall on a page of its own
            if joined(line).startswith("Summary of"):
                kind = "equity" if "Equity" in joined(line) else "sales"
                p["type"] = kind + "_grid"
                grids[kind][1].update(parse_summary(p["lines"][n:]))
    return grids


def check_grids(grids, ocr):
    """{(kind, comp): (severity, message)}; 2 = does not add up, 1 = stray characters."""
    problems = {}
    for kind, (columns, _) in grids.items():
        for name, column in columns.items():
            text = json.dumps(column, ensure_ascii=False)
            if ocr and name != "subject" and any(not c.isascii() for c in text):
                problems[kind, name] = (1, f"{kind} {name}: some characters could not be read")
        for name, message in check_comps(kind, columns):
            problems[kind, name] = (2, message)
    return problems


def page_type(text):
    for needle, name in (
        ("EVIDENCE SUBMISSION PACKET", "cover"),
        ("EVIDENCE PACKET", "cover"),
        ("Request for 14 Day", "cad_letter"),
        ("Appraisal Type and Scope", "subject"),
        ("MARKET COMPARABLE SALES MAP", "sales_map"),
        ("Sales Comparables Map", "sales_map"),
        ("EQUITY COMPARABLES MAP", "equity_map"),
        ("Equity Comparables Map", "equity_map"),
        ("LAND EQUITY MAP", "equity_map"),
        ("PROPERTY FIELD REVIEW CARD", "field_card"),
        ("PUBLIC CARD WITH SKETCH", "field_card"),
        ("BPP CARD", "field_card"),
        ("SALES FOR MARKET AREA", "sales_list"),
        ("RatioSQFTClassCondition", "sales_list"),  # its next pages, or only the statistics
        ("SALES RATIO STATISTICS", "sales_list"),
        ("COD                  ", "sales_list"),
        ("Land Sales by Region", "land_sales"),
        ("Sales Comparison Grid", "sales_grid"),
        ("Equity Comparison Grid", "equity_grid"),
        ("COMPARABLE SALES ANALYSIS", "sales_grid"),
        ("EQUITY ANALYSIS", "equity_grid"),
        ("Summary of Equity", "equity_grid"),
    ):
        if needle in text:
            return name
    return "other"


def parse_land_grid(text):
    """Denton's vacant-land grids: 'Attribute | SUBJECT | COMP 1 ...' then a value conclusion."""
    def cells(line):  # (centre, text) for each run of words separated by 2+ spaces
        return [((m.start() + m.end()) / 2, m.group()) for m in re.finditer(r"\S+(?: \S+)*", line)]

    lines = text.splitlines()
    for start, line in enumerate(lines):
        header = cells(line)
        if len(header) > 2 and header[0][1] == "Attribute" and header[1][1] == "SUBJECT":
            break
    else:
        return None
    names = ["subject" if t == "SUBJECT" else "comp_" + re.sub(r"\D", "", t) for _, t in header[1:]]
    centres = [c for c, _ in header[1:]]
    edge = centres[0] - (centres[1] - centres[0]) / 2
    columns, summary, last = {n: {} for n in names}, {}, None
    for n in range(start + 1, len(lines)):
        if "VALUE CONCLUSION" in lines[n]:
            tail = " ".join(lines[n:n + 6])
            m = re.search(r"\$([\d,]+)/ac\s+\S\s+([\d.]+) ac\s+=\s+\$([\d,]+)", tail)
            if m:
                summary["median"] = {"value": number(m[3]), "value_per_acre": number(m[1]),
                                     "subject_acres": number(m[2])}
            break
        row = cells(lines[n])
        if not row:
            continue
        label = " ".join(t for c, t in row if c < edge)
        key = snake(label.replace("$", "price per ")) if label else (last and last + "_2")
        last = snake(label.replace("$", "price per ")) if label else last
        for c, t in row:
            if c >= edge and key:
                name = names[min(range(len(centres)), key=lambda i: abs(centres[i] - c))]
                columns[name]["prop_id" if key == "property_id" else key] = (
                    t if key in ("property_id", "isd", "market_area", "state_code") else number(t))
    return columns, summary


def first(pattern, text):
    m = re.search(pattern, text)
    return m.group(1).strip() if m else None


def owner_name(card, property_id):
    """The owner is printed beside the property ID and can wrap over the lines below, in the
    same column, until the mailing address starts."""
    lines = [[(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", line)] for line in card.splitlines()]
    for n, cells in enumerate(lines):
        texts = [text for _, text in cells]
        if len(texts) < 3 or texts[0] != property_id:
            continue
        if len(texts) > 3 and (texts[3].isdigit() or texts[2] == "Unknown"):
            x, owner = cells[2]
        elif texts[2].isdigit():  # some cards print no address beside the property ID
            x, owner = cells[1]
        else:  # "SPEARS  DAVID": a double space inside the name
            end = next((i for i, text in enumerate(texts) if i > 3 and text.isdigit()), None)
            if not end or any(cells[i + 1][0] - cells[i][0] - len(texts[i]) > 3 for i in range(2, end - 1)):
                continue
            x, owner = cells[2][0], " ".join(texts[2:end])
        for below in lines[n + 1:n + 5]:
            more = next((text for at, text in below if abs(at - x) <= 1), None)
            if not more and owner.endswith("&"):  # the second name can follow after a gap
                continue
            if not more or re.match(r"\d|P\.? ?O\.? BOX|C/O|ATTN|%", more):
                break
            owner += " " + more
        return owner
    return None


SALE = re.compile(r"\s*(\d+)\s+(.*?)\s{2,}(?:([\d,.]+)\s+)?(?:([A-Z]\S*)\s+)??(?:([A-Z])\s+)?(\S+)\s+"
                  r"(\d{4}-\d\d-\d\d)\s+\$([\d,]+)\s+([\d.]+)\s*")


def parse_sales_list(texts):
    """Travis: the market area's sales and their ratio statistics -> (sales, statistics, checks)."""
    sales, printed, checks = [], {}, []
    for line in "\n".join(texts).splitlines():
        m = SALE.fullmatch(line)
        if m:
            sales.append({"prop_id": m[1], "situs_address": m[2], "sqft": m[3] and number(m[3]), "class": m[4],
                          "condition": m[5], "market_area": m[6], "sale_date": m[7], "sale_price": number(m[8]),
                          "ratio": number(m[9])})
        elif "$" in line:
            checks.append(f"sales list: row not read: {' '.join(line.split())}")
        elif re.fullmatch(r"\s*[\d.,]+(\s+[\d.,]+){4}\s*", line):
            printed = dict(zip(("cod", "median", "mean", "high", "low"), map(number, line.split())))
    ratios = [s["ratio"] for s in sales]
    if ratios and printed:
        for name, value in (("median", statistics.median(ratios)), ("high", max(ratios)), ("low", min(ratios))):
            if abs(value - printed[name]) > 0.0011:
                checks.append(f"sales list: {name} ratio is {value:g}, the packet prints {printed[name]}")
    elif ratios or any(printed.values()):  # an area without sales prints zeros
        checks.append("sales list: sales or statistics missing")
    return sales, printed, checks


def parse_fields(doc, pages):
    text = {}
    for p in pages:
        text.setdefault(p["type"], []).append(p["text"])
    flat = {k: re.sub(r"\s+", " ", " ".join(v)) for k, v in text.items()}

    cover = flat.get("cover", "")
    subject = flat.get("subject", "")
    card = "\n".join(text.get("field_card", []))
    front = "\n".join(text.get("cover", []))
    doc["submission_date"] = (first(r"DATE OF SUBMISSION:\s*([\d/-]+)", cover)
                              or first(r"Date:\s*([A-Z][a-z]+ \d{1,2}, \d{4})", cover))
    doc["property_id"] = (first(r"CAD PARCEL ID#:\s*(\d+)", cover)
                          or first(r"PROPERTY ID:\s*(\d+)", cover)
                          or first(r"Parcel ID is:\s*(\d+)", subject)
                          or first(r"Property ID:\s*(\d+)", card))
    doc["subject"] = {
        "situs": first(r"commonly known as (.+?) The Subject", subject),
        "legal_description": first(r"legal description of the subject property is:\s*(.+?) The subject property is commonly", subject),
        "taxing_units": first(r"Taxing Units are:\s*([A-Z0-9]+(?:,\s*[A-Z0-9]+)*)\b", subject),
        "year_built": number(first(r"constructed in approximately (\d{4})", subject) or ""),
        "living_area_sqft": number(first(r"containing approximately ([\d.,]+) square feet of living", subject) or ""),
        "land_sqft": number(first(r"records is ([\d.,]+) square feet", subject) or ""),
    }

    # Denton prints these on the cover instead of a scope page.
    on_cover = {"situs": r"SITUS:[ \t]*(.*?)(?:[ \t]{2,}|$)", "legal_description": r"LEGAL:[ \t]*(.*?)(?:[ \t]{2,}|$)"}
    for key, pattern in on_cover.items():
        if not doc["subject"][key]:
            m = re.search(pattern, front, re.M)
            doc["subject"][key] = m[1].strip() or None if m else None
    doc["subject"]["legal_acres"] = number(first(r"LEGAL ACRES:\s*([\d.]+)", cover) or "") or None

    values = {}
    for label in ("IMPROVEMENTS", "LAND MARKET", "MARKET VALUE", "APPRAISED VALUE"):
        m = re.search(label + r"[ \t=+-]+([\d,]+|null)(?:[ \t=+-]+([\d,]+))?", card)
        if m:  # Tarrant prints 2025 and 2026, Denton only 2026
            values[snake(label)] = ({"2025": None if m[1] == "null" else number(m[1]), "2026": number(m[2])} if m[2]
                                    else {"2026": number(m[1])})
    doc["values"] = values
    doc["agent"] = first(r"AGENT:[ \t]*(\d+ \| .+?)(?:\s{2,}|$)", card)
    appeal = re.search(r"^\s*(20\d\d)\s+(\d{5,})\s+\S+\s+\S+\s+.*$", card, re.M)
    doc["appeal"] = {"year": int(appeal[1]), "id": appeal[2]} if appeal else None
    doc["owner"] = owner_name(card, doc["property_id"])

    sales = []
    for m in re.finditer(
            r"^\s*(\d+)\s+(\w+)\s+(\w+)\s+(\w+)\s+([\d,]+)\s+([\d.,]+)\s+(\d+/\d+/\d{4})"
            r"\s+\$\s*([\d,]+)\s+\$\s*([\d.,]+)\s+\$\s*([\d.,]+)\s*$",
            "\n".join(text.get("land_sales", [])), re.M):
        sales.append({"prop_id": m[1], "region": m[2], "subset": m[3], "market_area": m[4],
                      "sqft": number(m[5]), "acres": number(m[6]), "sale_date": m[7],
                      "sale_price": number(m[8]), "price_per_sqft": number(m[9]),
                      "price_per_acre": number(m[10])})
    doc["land_sales"] = sales


def parse(reader, ocr=None):
    pages, blank = [], []
    for i, page in enumerate(reader.pages, 1):
        text = page.extract_text(extraction_mode="layout") or ""
        if not text.strip():
            blank.append(i)
        pages.append({"page": i, "source": "text", "text": text.rstrip(), "lines": text_lines(text), "tol": TEXT_TOL,
                      "addresses": exact_addresses(page) if "Situs Address" in text and "Prop ID" in text else {}})

    doc = empty_fields()
    use_ocr = bool(blank and ocr)

    def read(scale):
        if use_ocr:
            for i, words in ocr(blank, scale).items():
                lines = ocr_lines(words)
                pages[i - 1].update(source="ocr", text="\n".join(map(joined, lines)), lines=lines, tol=OCR_TOL)
        return read_grids(pages)

    grids = read(SCALES[0])
    problems = check_grids(grids, use_ocr)
    # Comps that do not add up on an OCR page are read again at other sizes. A new
    # reading replaces the old one only if it is for the same property and adds up.
    for scale in SCALES[1:]:
        if not (use_ocr and problems):
            break
        again = read(scale)
        still_wrong = check_grids(again, use_ocr)
        for kind, column in list(problems):
            new = again[kind][0].get(column)
            old_id = grids[kind][0][column].get("prop_id")
            after = still_wrong.get((kind, column), (0, ""))
            if new and after[0] < problems[kind, column][0] and new.get("prop_id") == old_id:
                grids[kind][0][column] = new
                if after[0]:
                    problems[kind, column] = after
                else:
                    del problems[kind, column]
    doc["ocr_pages"] = [p["page"] for p in pages if p["source"] == "ocr" and p["text"]]
    for p in pages:
        for key in ("lines", "tol", "addresses"):
            p.pop(key)
    checks = [message for _, message in problems.values()]
    if blank and not ocr:
        checks.append(f"pages {blank} have no text and OCR is not available")

    parse_fields(doc, pages)
    for kind, (columns, summary) in grids.items():
        doc[kind + "_comparison"] = as_comparison(columns, summary)
        checks += check_median(kind, columns, summary)
    facts = {}
    for kind in ("equity", "sales"):
        facts.update(grids[kind][0].get("subject", {}))
    subject = doc["subject"]
    subject["year_built"] = subject["year_built"] or number(str(facts.get("year_blt_eff_yr_blt", "")).split(" /")[0]) or None
    for key, column in (("living_area_sqft", "living_area"), ("land_sqft", "land_sqft")):
        value = facts.get(column)
        subject[key] = subject[key] or (value["value"] if isinstance(value, dict) else value) or None
    listed = [p["text"] for p in pages if p["type"] == "sales_list"]
    if listed:
        doc["sales_list"], doc["sales_ratio_statistics"], problems = parse_sales_list(listed)
        checks += problems
    doc["checks"] = checks
    doc["pages"] = pages
    return doc
