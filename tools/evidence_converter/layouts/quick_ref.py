"""Quick Ref packets: Fort Bend, Williamson, Hays (named after the "Quick Ref ID" on every sheet).

A property card, then ruled grids: "Comparable Sales Report" and "Uniform and Equal
Comparables Report". OCR is only needed for a few pages with unreadable fonts.
"""
import re

from shared.packet import add_page, as_comparison, empty_fields
from shared.text import lines_of, number, numbers, page_items, snake

ID_LABELS = ("Quick Ref ID", "Quick Ref", "QuickRefID", "QuickRef")  # last one: per-sqft sales sheet
ALIASES = {"address": "situs_address", "saledate": "sale_date", "saleprice": "sale_price",
           "saletype": "sale_type", "landvalue": "land_value", "property": "property_number"}
TOTAL_ROWS = ("adjusted_sale_price_comps", "adj_sale_price", "adjusted_sale_price", "adj_value",
              "adj_market_value", "indicated_market_value")  # Hays equity; commercial equity grid
# Hays prints these without an "Adjustments" heading, and with names the general rule would miss
ADJUSTMENT_ROWS = {"ma_sf_value_adj", "non_ma_sf_value_adj", "ma_value_adj", "non_ma_value_adj",
                   "land_value_adj", "land_value_adjustment", "land_adjustment"}
SUMMARY_ROWS = {"median_value": "median", "median_adjusted_value": "median",
                "weighted_sales_value": "weighted_value", "indicated_value": "indicated_value",
                "subject_market_value": "indicated_value", "median_adj_ma_price_per_sqft": "median_price_per_sqft"}
MEDIAN = r"Equity Summary.*?Median (?:Adjusted|Indicated Market) Value\s+\$?([\d,]+)"
TEXT_ROWS = {"prop_id", "property_number", "neighborhood", "neighborhood_code", "neighborhood_group",
             "nbhd_code", "subdivision", "class", "land_table"}


def upright(items):
    """Some pages hold their text sideways: a header row then shares x instead of y."""
    for first, second in (("Owner Information", "Card Printed"), ("Subject", "Comp")):
        a = next((i for i in items if i[2] == first), None)
        b = next((i for i in items if i[2].startswith(second)), None)
        if a and b and abs(a[0] - b[0]) < 3 and abs(a[1] - b[1]) > 50:
            return [(y, 1000 - x, text) for x, y, text in items]
    return items


def parse_grid(items):
    """Columns of one grid page: {"subject" | "comp_N": {...}}, plus the summary. None if no grid."""
    lines = lines_of(items)
    lines = [line for line, (_, below) in zip(lines, lines[1:] + [(0, [(0, "")])])
             if not (below[0][1].startswith("Printed on") and len(line[1]) == 1 and line[1][0][1].isdigit())]  # page number
    heading = header_x = start = None
    for i, (_, cells) in enumerate(lines):
        texts = [t for _, t in cells]
        if "Subject" in texts and any(t.startswith("Comp") for t in texts):
            at = texts.index("Subject")
            heading = re.findall(r"Comp\w*\s*#?\s*(\d+)", " ".join(texts[at + 1:]))
            header_x = [x for x, t in cells[at:] if t == "Subject" or t.startswith("Comp")]
        elif heading is not None and texts[0] in ID_LABELS:
            start = i
            break
    if start is None:
        return None
    # the ID cells are left-aligned, so they give the left edge of every column
    ids = lines[start][1][1:]
    edges = [x for x, _ in ids]
    if lines[start][1][0][1] == "QuickRef" and len(header_x) > 1:  # this sheet centres its cells
        spacing = (header_x[-1] - header_x[0]) / (len(header_x) - 1)
        edges = [x - spacing / 2 for x in header_x]
    names = ["subject"] + [f"comp_{n}" for n in heading]
    names = names[:len(edges)]

    rows, summary = [], {}
    for _, cells in lines[start:]:
        label, values = [], {}
        for x, text in cells:
            column = sum(1 for edge in edges if x >= edge - 3) - 1
            if column < 0:
                label.append(text)
            else:
                values.setdefault(names[column], []).append(text)
        label = " ".join(label)
        if label.startswith("Printed on"):
            break
        if label.startswith("Equity Summary"):
            tail = " ".join(t for _, cells_ in lines[start:] for _, t in cells_)
            m = re.search(MEDIAN, tail)
            if m:
                summary["median"] = {"value": number(m[1])}
            break
        if label or not rows:
            rows.append((ID_LABELS[0] if label in ID_LABELS else label, values))
        else:  # a wrapped cell: add it to the line above
            for name, parts in values.items():
                rows[-1][1].setdefault(name, []).extend(parts)

    columns = {name: {} for name in names}
    adjusting = False
    for label, values in rows:
        if label.lower() == "adjustments":
            adjusting = True
            continue
        key = "prop_id" if label == ID_LABELS[0] else snake(label)
        key = ALIASES.get(key, key)
        if key in SUMMARY_ROWS:
            if "subject" in values:
                value = number(" ".join(values["subject"]))
                summary[SUMMARY_ROWS[key]] = {"value": value} if SUMMARY_ROWS[key] == "median" else value
            continue
        total = key in TOTAL_ROWS
        if total:
            key, adjusting = "ind_value", False
        for name, parts in values.items():
            text = " ".join(parts).replace("- ", "-") if key == "property_number" else " ".join(parts)
            value = text if key in TEXT_ROWS or key == "situs_address" else number(text)
            # "Land Adj" style rows have no "Adjustments" heading above them
            if name != "subject" and not total and (adjusting or key in ADJUSTMENT_ROWS
                                                     or re.search(r"(?<!value)_adj$", key)):
                columns[name].setdefault("adjustments", {})[key] = value
            else:
                columns[name][key] = value
    # a further page can print the heading of a comp it has no property for
    columns = {name: values for name, values in columns.items() if name == "subject" or values.get("prop_id")}
    return columns, summary


def check(kind, comps, subject):
    """The printed rows should add up to the printed adjusted value."""
    problems = []
    for comp in comps:
        label = f"{kind} comp_{comp['comp']}"
        adjustments = comp.get("adjustments", {})
        if "main_area_sale_price" in comp:  # per-sqft sales sheet: no adjustment rows to add up
            continue
        if "indicated_property_value" in comp:  # vacant land grid
            rows = [comp.get(k) for k in ("land_value", "tpa_adjustment", "size_adjustment",
                                          "indicated_land_value", "subject_final_building", "indicated_property_value")]
            if not numbers(*rows) or abs(sum(rows[:3]) - rows[3]) > 5 or abs(rows[3] + rows[4] - rows[5]) > 5:
                problems.append(f"{label}: land rows do not add up {rows}")
            continue
        if "net_adjustment_per_sq_ft" in comp:  # commercial equity grid works per sqft
            rows = [comp.get(k) for k in ("total_appr_value_sq_ft", "net_adjustment_per_sq_ft",
                                          "adjusted_value_per_sq_ft", "ind_value")]
            size = (subject or {}).get("size_sf")
            if (not numbers(*rows, size) or abs(rows[0] + rows[1] - rows[2]) > 0.02
                    or abs(rows[2] * size - rows[3]) > 5 + 0.006 * size):
                problems.append(f"{label}: per sqft rows do not add up {rows} x {size}")
            continue
        sales = kind == "sales"
        base = comp.get("time_adjusted_sale_price", comp.get("sale_price")) if sales else comp.get("total_appr_value", comp.get("market_value"))
        total = comp.get("ind_value")
        if not adjustments or not numbers(base, total, *adjustments.values()):
            problems.append(f"{label}: could not check (base={base}, ind={total})")
            continue
        area = comp.get("square_feet", 0)
        net = sum(v * area if k == "unit_price_adj" else v for k, v in adjustments.items())  # that one is per sqft
        slack = 5 + 0.005 * area  # rounding of each printed row
        per_sqft, subject_area = comp.get("adj_value_per_sqft"), (subject or {}).get("square_feet")
        if numbers(per_sqft, subject_area):
            # Value per sqft times the subject's size. The adjustments only add up exactly for comps
            # of the subject's size; for others the district applies a size effect it does not print.
            if abs(per_sqft * subject_area - total) > 5 + 0.005 * subject_area:
                problems.append(f"{label}: {per_sqft} x {subject_area} sqft != {total}")
            if area != subject_area:
                continue
        if abs(base + net - total) > slack:
            problems.append(f"{label}: {base} + {round(net)} != {total}")
    return problems


def ocr_rows(words, width, height):
    """OCR words [(x, y from top, word)] as fractions of the page -> [(y in points, [(x, word)])]."""
    rows = []
    for x, y, word in sorted(words, key=lambda w: w[1]):
        if not rows or y - rows[-1][0] >= 0.006:
            rows.append((y, []))
        rows[-1][1].append((x * width, word))
    return [((1 - y) * height, sorted(row)) for y, row in rows]


def turn(words):
    """A card scanned sideways: the words of one heading then sit on the same spot. Returns the words
    turned upright, or None if the page is already upright."""
    owner = next(((x, y) for x, y, w in words if w == "Owner"), None)
    if not owner or not any(w == "Information" and abs(x - owner[0]) < 0.003 and abs(y - owner[1]) < 0.003
                            for x, y, w in words):
        return None
    right = owner[0] > 0.5  # which side of the sheet the top of the card is on
    return [((y if right else 1 - y) + i * 1e-7, 1 - x if right else x, w) for i, (x, y, w) in enumerate(words)]


def join_cells(rows):
    """Items with touching words joined, so a card heading is one item as in a text layer."""
    items = []
    for y, row in rows:
        cells = []
        for x, word in row:
            end = x + 4.5 * len(word)  # rough width of a word
            if cells and x - cells[-1][2] < 6:
                cells[-1][1] += " " + word
                cells[-1][2] = end
            else:
                cells.append([x, word, end])
        items += [(x, y, text) for x, text, _ in cells]
    return items


def page_type(text):
    if "Comparable Sales Report" in text:
        return "sales_grid"
    if "Uniform and Equal" in text:
        return "equity_grid"
    if "Card Printed" in text:
        return "field_card"
    if "ARB Information Packet" in text or "Property Tax Protest" in text:
        return "cover"
    if "PRICE PER AC" in text and "SaleDate" in text:
        return "land_sales"
    return "other"


def land_sales(text):
    """Hays's sheet for vacant land: one sale per property, price per acre in the last column."""
    sales, _, subject = text.partition("SUBJECT")
    ids = re.findall(r"^R\d+", sales, re.M)
    rows = re.findall(r"(\d\d-[A-Z][a-z]{2}-\d\d)\s+\$([\d,.]+)\s+\$([\d,.]+)\s+\$([\d,.]+)\s+([\d.]+)\s+\$([\d,.]+)", sales)
    found = re.search(r"^R\d+", subject, re.M)
    keys = ("sale_price", "improvement_value", "land_value", "acres", "price_per_acre")
    return found and found[0], [{"prop_id": prop_id, "sale_date": date, **dict(zip(keys, map(number, values)))}
                                for prop_id, (date, *values) in zip(ids, rows)] if len(ids) == len(rows) else []


def card_fields(doc, items):
    """Read the property card (the first one in the packet)."""
    def find(label):  # the topmost: table headings further down repeat some labels
        return max(((x, y) for x, y, t in items if t.startswith(label)), key=lambda at: at[1], default=None)

    def below(label, pattern=r".", depth=45, left=8, right=70):
        at = find(label)
        if at:
            hits = sorted((-y, t) for x, y, t in items
                          if at[0] - left <= x <= at[0] + right and 0 < at[1] - y <= depth and re.search(pattern, t))
            if hits:
                return hits[0][1]
        return None

    owner = below("Owner Information", depth=22, left=90, right=20)
    doc["owner"] = re.sub(r"\s*\([O0]\d+\)\s*$", "", owner) if owner else None
    market = below("Market Value", r"^\$", depth=30, left=5, right=40)
    assessed = below("Assessed Value", r"^\$", depth=30, left=5, right=40)
    doc["submission_date"] = below("Card Printed", r"\d\d/\d\d/\d{4}", depth=30, left=10, right=20)
    doc["subject"]["situs"] = below("Property Situs Address", depth=20, left=3, right=20)
    units = below("Taxing Unit Information", depth=20, left=3, right=20)
    doc["subject"]["taxing_units"] = units.replace(";", ",") if units else None

    top, bottom = find("Property ID and Legal"), find("Property Situs Address")
    if top and bottom:
        block = sorted((-y, t) for x, y, t in items
                       if top[0] - 3 <= x <= top[0] + 20 and bottom[1] < y < top[1] and not t.startswith("Tax Year"))
        texts = [t for _, t in block]
        if texts and re.fullmatch(r"[A-Z]\d+", texts[0]):
            doc["property_id"] = texts[0]
            doc["subject"]["legal_description"] = " ".join(texts[2:]) or None

    totals = [number(t) for _, cells in lines_of(items) for i, (_, word) in enumerate(cells)
              if word == "TOTAL" and i + 1 < len(cells) for t in [cells[i + 1][1]]]
    totals = [t for t in totals if isinstance(t, int)]
    values = {}
    if market:
        values["market_value"] = {"2026": number(market)}
    if assessed:
        values["appraised_value"] = {"2026": number(assessed)}
    # TOTAL appears as: improvements, land area, land market value, agricultural value
    if len(totals) >= 3:
        values["improvements"] = {"2026": totals[0]}
        values["land_market"] = {"2026": totals[2]}
    doc["values"] = values


def parse(reader, ocr=None):
    """reader: pypdf PdfReader. ocr(page_numbers) -> {page: [(x, y, word)]}, for unreadable pages."""
    pages, raw = [], []
    for i, page in enumerate(reader.pages, 1):
        text, items = page_items(page)
        items = upright(items)
        raw.append(items)
        pages.append({"page": i, "type": page_type(text), "source": "text",
                      "text": "\n".join("    ".join(t for _, t in cells) for _, cells in lines_of(items))})

    doc = empty_fields()
    # Pages with no text, or with fonts that extract as blanks (digits only, or a grid with no cells)
    unreadable = [p["page"] for p in pages if p["type"] == "other" and
                  (len(re.findall(r"[A-Za-z]", p["text"])) < 30 or "EFF. ACRES" in p["text"]
                   or ("Subject" in p["text"] and "Comp" in p["text"]))]
    if unreadable and ocr:
        for n, words in ocr(unreadable).items():
            if not words:
                continue
            box = reader.pages[n - 1].mediabox
            width, height = float(box.width), float(box.height)
            if reader.pages[n - 1].rotation % 180:
                width, height = height, width
            turned = turn(words)
            if turned:
                words, width, height = turned, height, width
            rows = ocr_rows(words, width, height)
            text = "\n".join(" ".join(w for _, w in row) for _, row in rows)
            kind = page_type(text)
            raw[n - 1] = (join_cells(rows) if kind == "field_card" else
                          [(x, y, w) for y, row in rows for x, w in row])
            pages[n - 1].update(source="ocr", text=text, type=kind)
            doc["ocr_pages"].append(n)

    everything = " ".join(p["text"] for p in pages)
    m = re.search(r"\bF-(\d+)-(20\d\d)\b", everything)
    if m:
        doc["appeal"] = {"year": int(m[2]), "id": m[1]}
    card = next((items for p, items in zip(pages, raw) if p["type"] == "field_card"), None)
    if card:
        card_fields(doc, card)

    grids = {"sales": [], "equity": []}
    for p, items in zip(pages, raw):
        kind = {"sales_grid": "sales", "equity_grid": "equity"}.get(p["type"])
        grid = kind and parse_grid(items)
        if grid:
            add_page(grids[kind], *grid)

    checks = []
    for kind, found in grids.items():
        comparisons = [c for c in (as_comparison(g["columns"], g["summary"]) for g in found) if c]
        if kind == "equity" and len(comparisons) == 1 and not comparisons[0]["summary"]:
            # the summary can fall on a last page of its own, with no grid
            m = re.search(MEDIAN, " ".join(p["text"] for p in pages if p["type"] == "equity_grid"), re.S)
            if m:
                comparisons[0]["summary"] = {"median": {"value": number(m[1])}}
        doc[kind + "_comparison"] = comparisons[0] if comparisons else None
        if len(comparisons) > 1:  # packets with more than one building
            doc[kind + "_other_comparisons"] = comparisons[1:]
        for comparison in comparisons:
            checks += check(kind, comparison["comps"], comparison["subject"])

    facts = {}
    for kind in ("equity", "sales"):
        if doc[kind + "_comparison"]:
            facts.update(doc[kind + "_comparison"]["subject"] or {})
    subject = doc["subject"]
    for key, names in (("year_built", ("year_built", "actual_year_built")),
                       ("living_area_sqft", ("living_area_sf", "square_foot_living_area", "square_feet", "main_area_sqft", "size_sf"))):
        subject[key] = next((facts[n] for n in names if isinstance(facts.get(n), int)), None)
    if not doc["property_id"]:
        cover = next((p["text"] for p in pages if p["type"] == "cover"), "")
        m = re.search(r"\b([RMP]\d{4,})\b", cover)
        doc["property_id"] = facts.get("prop_id") or (m[1] if m else None)

    if not card:  # Hays packets are mostly just the comp sheets
        subject["situs"] = facts.get("situs_address")
        year = re.search(r"Year:\s+(20\d\d)", everything)
        if year and isinstance(facts.get("market_value"), int):
            doc["values"] = {"market_value": {year[1]: facts["market_value"]}}
    for p in pages:
        if p["type"] == "land_sales":
            prop_id, doc["land_sales"] = land_sales(p["text"])
            doc["property_id"] = doc["property_id"] or prop_id
            if not doc["land_sales"]:
                checks.append(f"page {p['page']}: land sales could not be read")
    doc["checks"] = checks
    doc["pages"] = pages
    return doc
