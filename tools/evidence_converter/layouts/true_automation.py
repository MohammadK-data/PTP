"""True Automation packets: Bexar. Its comp grid parser also reads Collin (see comp_grids.py).

A cover letter, the property card, calculation worksheets, two long lists (sales and
equity properties) and the comp grids, usually two comps to a page. Adds sales_list,
equity_list and sales_history to the usual fields.
"""
import re
import statistics

from shared.packet import add_page, as_comparison, empty_fields
from shared.text import number, numbers, page_items, snake

COMP_HEADING = re.compile(r"\*?\s*Comp #(\d+)")
TEXT_ROWS = {"prop_id", "geo_id", "situs_address", "neighborhood", "mapsco", "sale_date",
             "financing_code", "sale_type_conf_level", "class", "sale_id", "state_code", "map_id",
             "sale_adj_reason", "school", "zoning", "sale_type", "sale_ratio_code", "topography", "utilities"}
ADJUSTED_ROWS = {"land_value_adj": ("land_value", "land_value"), "class_adj": ("sub_class", "class"),
                 "pct_good_adjustment": ("pct_good", "pct_good"),
                 "neighborhood_adj": ("neighborhood", "neighborhood"),
                 "secondary_pid_imp_adj": ("secondary_pid_imp", "secondary_pid_imp"),
                 }  # row -> (value key, adjustment key)
RENAMES = {"situs": "situs_address", "indicated_value": "ind_value", "indicated_value_sqft": "ind_value_sqft"}
MEDIAN_ROWS = ("median_value_sqft", "median_equity_value_sqft")
WRAPPED_ONTO = ("neighborhood", "mapsco", "sale_date", "market_value", "school")
SUMMARY_ROW = re.compile(r"(median|average|weighted)_.+")  # about the whole grid, not one property


def page_type(text):
    flat = " ".join(text.split())
    if "PROPERTY APPRAISAL INFORMATION" in flat:
        return "field_card"
    if "Calculation Worksheet" in flat:
        return "worksheet"
    if "GEO ID" in flat and "Subject" in flat and "Comp #" in flat:
        return "sales_grid" if "Adj Sale Price" in flat else "equity_grid"
    m = re.search(r"Residential (Sale|Equity) Taxpayer Evidence Packet Report", flat)
    if m:
        return "sales_list" if m[1] == "Sale" else "equity_list"
    if "ACCOUNT NUMBER:" in flat:
        return "cover"
    return "other"


def rows_of(items):
    """[[(x, text)]] from the top of the page down; cells at the same x keep their stream order."""
    rows = []
    for n, (x, y, text) in sorted(enumerate(items), key=lambda i: -i[1][1]):
        if not rows or rows[-1][0] - y >= 2.5:
            rows.append((y, []))
        rows[-1][1].append((round(x), n, x, text))
    return [[(x, text) for _, _, x, text in sorted(cells)] for _, cells in rows]


def parse_grid(items):
    """One grid page -> (columns, summary), or None."""
    rows = rows_of(items)
    start = next((i for i, cells in enumerate(rows) if any(t == "Subject" for _, t in cells)), None)
    if start is None:
        return None
    columns, edges, names = {}, [], []
    for x, text in rows[start]:
        m = COMP_HEADING.fullmatch(text)
        if text == "Subject" or m:
            name = f"comp_{m[1]}" if m else "subject"
            names.append(name)
            edges.append(x)
            columns[name] = {"starred": True} if text.startswith("*") else {}

    summary, segments, previous, since_situs = {}, False, None, 99
    for cells in rows[start + 1:]:
        label, values = [], {}
        for x, text in cells:
            column = sum(1 for edge in edges if x >= edge - 3) - 1
            if column < 0:
                label.append(text)
            else:
                values.setdefault(column, []).append((x, text))
        label = " ".join(" ".join(label).split())
        if label.startswith(("Picture", "Working document")):
            break
        key = snake(label)
        key = RENAMES.get(key, key)
        if label == "Segments & Adj":
            segments = True
        elif label:
            segments = False
        if key in MEDIAN_ROWS or SUMMARY_ROW.fullmatch(key):
            found = [number(t) for parts in values.values() for _, t in parts]
            if found:
                summary["median_value_per_sqft" if key in MEDIAN_ROWS else key] = found[0]
            continue
        since_situs = 0 if key == "situs_address" else since_situs + 1
        wrapped_from = "situs_address" if since_situs <= 3 else previous  # the field a long text runs on from
        previous = key or previous
        for column, parts in values.items():
            target, edge = columns[names[column]], edges[column]
            if segments:
                name = next((t for x, t in parts if x < edge + 15), None)
                if name is None:
                    continue
                together = re.fullmatch(r"([A-Z][A-Z0-9 /&-]*) (\d[\d,]*\.?\d*|None)", name)  # "MA 2708": name and area in one text
                area = number(together[2]) if together and together[2] != "None" else None
                row = {"name": together[1] if together else name, "area": area, "adj": None}
                for x, t in (p for p in parts if p[0] >= edge + 15):
                    # adjustments are flush right in the column, areas sit after the name
                    row["adj" if x + 4.6 * len(t) >= edge + 125 else "area"] = None if t == "None" else number(t)
                value = number(name)
                if isinstance(value, int):  # a bare number: the total value of detached improvements
                    if not value and row["adj"] is None:  # an empty slot
                        continue
                    row = {"name": "Detached improvements", "value": value, "area": None, "adj": row["adj"]}
                target.setdefault("segments", []).append(row)
            elif key in ADJUSTED_ROWS:
                value_key, adjustment_key = ADJUSTED_ROWS[key]
                for x, t in parts:
                    if x < edge + 15:
                        target[value_key] = number(t)
                    else:
                        target.setdefault("adjustments", {})[adjustment_key] = number(t)
            elif key:
                texts = [" ".join(t.split()) for _, t in parts]
                if key in WRAPPED_ONTO and wrapped_from:  # the text above may run on into this row
                    own = [t for t in texts[-1:] if not re.search(r"\bTX\b", t)
                           and (key != "sale_date" or re.fullmatch(r"[\d/]+/[\d/]+", t))]
                    more = texts[:len(texts) - len(own)]
                    if more:
                        target[wrapped_from] = " ".join([str(target.get(wrapped_from, "")), *more]).strip()
                    texts = own
                    if not texts:
                        continue
                text = " ".join(texts)
                target[key] = text if key in TEXT_ROWS else number(text)
            elif wrapped_from in ("situs_address", "sale_adj_reason"):
                target[wrapped_from] = " ".join([str(target.get(wrapped_from, "")), *(t for _, t in parts)]).strip()
    for column in columns.values():
        if isinstance(column.get("situs_address"), str):
            column["situs_address"] = " ".join(column["situs_address"].split())
    return columns, summary


def check(kind, comparison):
    """Extraction check: the printed rows should add up. Also notes what the district puts
    in a comp's net adjustment without printing a row for it."""
    problems = []
    area = (comparison["subject"] or {}).get("living_area")
    for comp in comparison["comps"]:
        label = f"{kind} comp_{comp['comp']}"
        base = comp.get("adj_sale_price" if kind == "sales" else "market_value")
        net, total = comp.get("net_adjustment"), comp.get("ind_value")
        subtotal = comp.get("segment_adj_subtotal")
        if not numbers(base, net, total, subtotal):
            problems.append(f"{label}: could not check (base={base}, net={net}, ind={total})")
            continue
        segments = sum(s["adj"] for s in comp.get("segments", []) if isinstance(s["adj"], int))
        if abs(segments - subtotal) > 3:
            problems.append(f"{label}: segments add to {segments}, printed {subtotal}")
        if abs(base + net - total) > 2:
            problems.append(f"{label}: {base} + {net} != {total}")
        other = net - subtotal - sum(v for v in comp.get("adjustments", {}).values() if isinstance(v, int))
        if abs(other) > 3:  # both grids do this; the district prints no row for it
            comp["adjustment_not_printed"] = other
        per_sqft = comp.get("ind_value_sqft")
        if numbers(per_sqft, area) and area and abs(total / area - per_sqft) > 0.02:
            problems.append(f"{label}: {total} / {area} sqft != {per_sqft}")
    printed = comparison["summary"].get("median_value_per_sqft")
    values = [c["ind_value_sqft"] for c in comparison["comps"] if numbers(c.get("ind_value_sqft"))]
    if numbers(printed) and values:
        comparison["summary"]["median_of_listed_comps_per_sqft"] = round(statistics.median(values), 2)
    return problems


LIST_TAIL = re.compile(r"(?:(\d+(?:\.\d+)?) )?(\d*\.\d+) \$(-?[\d,]+) (\d+\.\d\d)$")
SALE_MONEY = re.compile(r"\$([\d,]+) (\d{1,2}/\d{1,2}/\d{4}) (?:([\d,]+) )?\$([\d,]+) (?:\$([\d,]*\.\d\d))?")
EQUITY_ROW = re.compile(r"(\S+) (\d+) (?:([\d,]+) )?\$([\d,]+) (?:\$([\d,]*\.\d\d) )?(?:(\d{4}|0) )?"
                        r"(\d*\.\d+) \$(-?[\d,]+) (\d+\.\d\d)")


def parse_list(kind, items):
    """Rows of a sales or equity list page -> (records, unread lines)."""
    records, unread = [], []
    for cells in rows_of(items):
        text = " ".join(" ".join(t for _, t in cells).split())
        if "$" not in text:
            if records and cells and 100 <= cells[0][0] < 200:  # the city line under an address
                records[-1]["situs_address"] += " " + " ".join(cells[0][1].split())
            continue
        subject = text.startswith("**")
        cells = [(x, " ".join(t.split())) for x, t in cells if t != "**"]

        def within(low, high):
            return " ".join(t for x, t in cells if low <= x < high).replace("** ", "")

        if kind == "sales":
            left = within(0, 415)  # a long street name can run into the price as one item
            money = SALE_MONEY.search(left)
            head = money and re.match(r"(\S+) (\d+)(?: (.*))?$", left[:money.start()].strip())
            tail = LIST_TAIL.search(within(600, 900))
            if not (head and money and tail):
                unread.append(text)
                continue
            described = within(415, 550).split()
            year = described.pop() if described and re.fullmatch(r"\d{4}", described[-1]) else None
            described += [None] * 4
            address = f"{head[3] or ''} {left[money.end():].strip()}".strip()
            records.append({
                "neighborhood": head[1], "prop_id": head[2], "situs_address": address, "subject": subject,
                "adj_sale_price": number(money[1]), "sale_date": money[2],
                "living_area": number(money[3]) if money[3] else None, "market_value": number(money[4]),
                "sale_price_sqft": number(money[5]) if money[5] else None,
                "state_code": described[0], "class": described[1], "sub_class": described[2],
                "condition": described[3], "eff_year": int(year) if year else None,
                "heat": within(550, 576) or None, "cool": within(576, 600) or None,
                "stories": number(tail[1]) if tail[1] else None, "land_acres": float(tail[2]),
                "add_value": number(tail[3]), "pct_complete": float(tail[4])})
        else:
            left = " ".join(t for x, t in cells if x < 100 or 200 <= x < 415 or 505 <= x < 540)
            row = EQUITY_ROW.match(left.replace("** ", ""))
            if not row:
                unread.append(text)
                continue
            described = within(415, 505).split() + [None] * 5
            score = within(730, 900)
            records.append({
                "neighborhood": row[1], "prop_id": row[2], "situs_address": within(100, 200), "subject": subject,
                "living_area": number(row[3]) if row[3] else None, "market_value": number(row[4]),
                "market_value_sqft": number(row[5]) if row[5] else None,
                "eff_year": int(row[6]) or None if row[6] else None, "land_acres": float(row[7]),
                "add_value": number(row[8]), "pct_complete": float(row[9]),
                "state_code": described[0], "class": described[1], "sub_class": described[2],
                "condition": described[3], "stories": number(described[4]) if described[4] else None,
                "heat": within(540, 570) or None, "cool": within(570, 600) or None,
                "score": float(score) if re.fullmatch(r"\d+\.\d+", score) else None})
    return records, unread


def labelled(rows):
    """'Geo ID:' followed by its value on the same row -> {label: value}, first one wins."""
    found = {}
    for cells in rows:
        for (_, label), (_, value) in zip(cells, cells[1:]):
            if label.endswith(":"):
                found.setdefault(label[:-1], " ".join(value.split()))
    return found


def parse(reader, ocr=None):
    """reader: pypdf PdfReader. ocr(page_numbers) -> {page: [(x, y, word)]}, for blank pages."""
    pages, raw = [], []
    for i, page in enumerate(reader.pages, 1):
        text, items = page_items(page)
        raw.append(items)
        pages.append({"page": i, "type": page_type(text), "source": "text",
                      "text": "\n".join("    ".join(t for _, t in cells) for cells in rows_of(items))})

    doc = {**empty_fields(), "sales_history": []}
    subject = doc["subject"]
    subject.update(geo_id=None, neighborhood=None)
    blank = [p["page"] for p, items in zip(pages, raw) if not items]
    if blank and ocr:
        for n, words in ocr(blank).items():
            if words:
                pages[n - 1].update(source="ocr", text=" ".join(w for _, _, w in words))
                doc["ocr_pages"].append(n)

    lot_sizes, acres, lists, unread = [], [], {"sales": [], "equity": []}, []
    grids = {"sales": [], "equity": []}
    for p, items in zip(pages, raw):
        kind = p["type"]
        if kind == "cover" and not doc["submission_date"]:
            lines = [t for _, _, t in items]
            date = next((t for t in lines if re.fullmatch(r"\d\d/\d\d/\d\d", t)), None)
            doc["submission_date"] = f"{date[:6]}20{date[6:]}" if date else None
            code = next((i for i, t in enumerate(lines) if t.startswith("#")), None)
            doc["agent"] = lines[code + 1] if code is not None and code + 1 < len(lines) else None
            found = labelled(rows_of(items))
            doc["property_id"] = doc["property_id"] or found.get("ACCOUNT NUMBER")
            subject["situs"] = subject["situs"] or found.get("SITUS")
        elif kind == "worksheet":
            found = labelled(rows_of(items))
            if "Ownership Percentage" in found or "Geo ID" in found:
                subject["geo_id"] = found.get("Geo ID")
                subject["legal_description"] = found.get("Legal Description")
                subject["situs"] = found.get("Situs") or subject["situs"]
                subject["neighborhood"] = found.get("Neighborhood")
                owner = found.get("Owner")
                doc["owner"] = re.sub(r"^\d+\s+", "", owner) if owner else None

                def money(*labels):
                    got = [number(found[k]) for k in labels if k in found]
                    return sum(got) if got and numbers(*got) else None

                for key, value in (
                        ("improvements", money("Improvement Homesite", "Improvement Non-Homesite")),
                        ("land_market", money("Land Homesite", "Land Non-Homesite", "Ag Market", "Timber Market")),
                        ("market_value", money("Market")), ("appraised_value", money("Appraised Value")),
                        ("assessed_value", money("Assessed Value"))):
                    if value is not None:
                        doc["values"][key] = {"2026": value}
            if "Land Detail ID" in found:
                size, acre = number(found.get("Square Feet", "")), number(found.get("Acres", ""))
                if numbers(size):
                    lot_sizes.append(size)
                if numbers(acre):
                    acres.append(acre)
        elif kind == "field_card" and not subject["taxing_units"]:
            units = [t.split()[0] for x, _, t in items if 525 <= x <= 535 and t.endswith("%")]
            subject["taxing_units"] = ",".join(units) or None
            history = False
            for cells in rows_of(items):
                line = " ".join(" ".join(t for x, t in cells if x < 385).split())
                if line.startswith("SALE DT"):
                    history = True
                    continue
                if line.startswith("SUBD:"):
                    history = False
                sale = history and re.match(r"(\d\d/\d\d/\d{4}) (?:([\d,]+) )?(.*)", line)
                if sale:
                    doc["sales_history"].append({"date": sale[1], "price": number(sale[2]) if sale[2] else None,
                                                 "grantor_deed": sale[3]})
                built = re.match(r"LA\d? .*? (\d{4}) \d{4} ", line + " ")
                if built:
                    subject["year_built"] = subject["year_built"] or int(built[1])
            built = re.search(r"^LA\d?\s.*?\s(\d{4})\s+\d{4}\s", p["text"], re.M)
            if built:
                subject["year_built"] = subject["year_built"] or int(built[1])
        elif kind in ("sales_list", "equity_list"):
            records, missed = parse_list(kind.split("_")[0], items)
            lists[kind.split("_")[0]] += records
            unread += [f"{kind} page {p['page']}: row not read: {line}" for line in missed]
        elif kind in ("sales_grid", "equity_grid"):
            grid = parse_grid(items)
            if grid:
                add_page(grids[kind.split("_")[0]], *grid)

    # A short packet (new construction) may hold no worksheet: take what the card prints
    card = " ".join(" ".join(p["text"] for p in pages if p["type"] == "field_card").split())
    if not doc["owner"]:
        m = re.search(r"OWNER ID (.+?) IMPROVEMENTS", card)
        doc["owner"] = m[1] if m else None
    for key, label in (("market_value", "MARKET VALUE"), ("appraised_value", "APPRAISED VALUE"),
                       ("assessed_value", "ASSESSED VALUE")):
        m = key not in doc["values"] and re.search(label + r" = ([\d,]+)", card)
        if m:
            doc["values"][key] = {"2026": number(m[1])}

    subject["land_sqft"] = round(sum(lot_sizes), 2) if lot_sizes else None
    subject["legal_acres"] = round(sum(acres), 4) if acres else None

    checks = list(unread)
    for kind, found in grids.items():
        comparisons = [c for c in (as_comparison(g["columns"], g["summary"]) for g in found) if c]
        doc[kind + "_comparison"] = comparisons[0] if comparisons else None
        if len(comparisons) > 1:
            doc[kind + "_other_comparisons"] = comparisons[1:]
        for comparison in comparisons:
            checks += check(kind, comparison)
    for kind in ("sales", "equity"):
        columns = (doc[kind + "_comparison"] or {}).get("subject") or {}
        for key, name in (("year_built", "actual_year_built"), ("living_area_sqft", "living_area")):
            if isinstance(columns.get(name), int):
                subject[key] = subject[key] if key == "year_built" and subject[key] else columns[name]
    if not subject["living_area_sqft"]:
        subject["living_area_sqft"] = next(
            (r["living_area"] for r in lists["equity"] + lists["sales"] if r["subject"]), None)

    doc["sales_list"], doc["equity_list"] = lists["sales"], lists["equity"]
    doc["checks"] = checks
    doc["pages"] = pages
    return doc
