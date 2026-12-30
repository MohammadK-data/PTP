"""HCAD evidence packets: Harris.

About 35 pages: a summary, the property description, an equity grid and a sales grid with up to
five comps each, the neighborhood's sales, vacant land sales (three lists), a page of adjustment
calculations for every comp, and the cost calculation. Most pages are printed sideways. Column
positions differ from page to page, so cells are placed by the headings printed on their own page.
"""
import re

from shared.packet import as_comparison, empty_fields
from shared.text import drawn_items, number, numbers, snake

PAGE_TYPES = {"APPRAISAL EVIDENCE SUMMARY": "evidence_summary", "PROPERTY DESCRIPTION": "property_description",
              "EQUITY ANALYSIS": "equity_grid", "COMPARABLE SALES REPORT": "sales_grid",
              "VACANT LAND SALES TRANSACTIONS": "land_sales", "SALES TRANSACTIONS FOR": "sales_list",
              "ADJUSTMENT CALCULATIONS": "adjustments", "MARKET TRENDED COST": "cost_calculation",
              "An error occurred on the server": "print_error"}
# grid label -> key, or two keys where the cell holds two values ("2023 / NA")
GRID_ROWS = {
    "Account": "prop_id", "Property Address": "situs_address", "Nbhd / Nbhd Group": "neighborhood neighborhood_group",
    "Distance From Subject (MI)": "distance", "State Class / Property Use": "state_class property_use",
    "Living Area (SF)": "living_area", "Year Built / Remodeled": "year_built year_remodeled",
    "CDU / Percent Good": "cdu percent_good", "Total Rooms / Bedrooms": "total_rooms bedrooms",
    "Full / Half Baths": "full_baths half_baths", "Exterior Wall / Percent": "exterior_wall exterior_wall_pct",
    "Land Size (SF)": "land_sqft", "Noticed Land Value": "land_value", "Noticed Market Value": "market_value",
    "Gross Adj Imps / Net Adj Incl Land": "gross_adj net_adj", "Gross Adj PSF / Net Adj PSF": "gross_adj_sqft net_adj_sqft",
    "Adjusted Market Value": "ind_value", "Adjusted Market Value PSF": "ind_value_sqft",
    "Time Adjusted Sale Price": "time_adj_sale_price", "Final Adjusted Sale Price": "ind_value"}
TEXT_KEYS = {"prop_id", "situs_address", "neighborhood", "neighborhood_group", "land_use_code", "isd", "market_area",
             "facet", "key_map", "sale_id", "code", "site_code"}
LIST_END = re.compile(r"Page \d+$|Source Codes|Validity Codes|Qualified Codes|Parcel Status Codes|The list above|"
                      r"The sales information|\* ?(Land Influence|The Harris)|\*$|Land Influence|\(R\) More than")


def value_of(key, text):
    text = text.strip()
    if text in ("NA", "N/A", ""):
        return None
    if key == "prop_id":
        return text.replace("-", "")
    if key in TEXT_KEYS:
        return text
    if m := re.fullmatch(r"(\d+)/(\d+)/(\d{4})", text):
        return f"{m[3]}-{m[1]:0>2}-{m[2]:0>2}"
    text = re.sub(r"^\((\$?)([\d,.]+)\)$", r"\1-\2", text)  # ($5,544)
    if text.startswith("$"):
        text = text.rstrip("* ")  # * = land influence applied
    return number(text[:-1] if re.fullmatch(r"-?[\d.]+%", text) else text)


def read_items(page):
    """[(x, y from the top, text)] as the page is seen. Hyphens and a few other signs are drawn
    apart from the words around them; they are put back together here."""
    items = []
    after_sign, end, slack = False, 0, 0  # end: about where the last piece ended
    height = float(page.mediabox.height)
    for x, y, text in drawn_items(page, keep_spaces=True):
        x, y = (float(y), float(x)) if page.rotation == 90 else (float(x), height - float(y))
        sign = not re.search(r"[A-Za-z0-9#*]", text)
        if items and abs(items[-1][1] - y) < 0.6 and (sign or after_sign) and -slack < x - end < slack:
            items[-1][2] += text
        else:
            items.append([x, y, text])
        after_sign, end, slack = sign, x + width(text), 7 + 0.5 * width(text)  # titles are set larger
    return [(x, y, " ".join(text.split())) for x, y, text in items]


def width(text):
    return sum(2.2 if c in " .,-/|:'()\xa0I" else 5.2 if c.isupper() else 4.1 for c in text)


def page_text(items):
    lines = {}
    for x, y, text in items:
        lines.setdefault(round(y), []).append((x, text))
    return "\n".join("  ".join(t for _, t in sorted(cells)) for _, cells in sorted(lines.items()))


def find(items, text, default=None):
    """(x, y) of the first item with this text, from the top."""
    return min(((x, y) for x, y, t in items if t == text), key=lambda at: at[1], default=default)


def beside(items, label, right=9999):
    """The last text on the line of a label, and what of it wrapped to the next line."""
    at = next(((x, y) for x, y, t in items if t == label or len(label) > 25 and t.startswith(label[:25])), None)
    cells = at and [(x, t) for x, y, t in items if abs(y - at[1]) < 2 and at[0] < x < right]
    if not cells:
        return None
    return " ".join([max(cells)[1]] + [t for x, y, t in items if 5 < y - at[1] < 11.5 and at[0] + 30 < x < right])


# ---- summary and property description ----

def parse_evidence_summary(items):
    title = find(items, next(t for _, _, t in items if "EVIDENCE SUMMARY" in t))
    owner = " ".join(t for x, y, t in sorted(items, key=lambda i: (i[1], i[0])) if x > title[0] + 170 and y < 72)
    middle, right = find(items, "Building Characteristics"), find(items, "Additional Information")
    edge = find(items, "New Owner Date", right)[0]
    out = {"owner": owner or None}
    for label in ("Number of Bldgs", "Building % Complete (Bldg 1)", "Year Built / Remodeled", "Effective Year Built (Bldg 1)",
                  "Total Living Area (All Bldgs)", "Total Bedrooms (All Bldgs)", "Total Baths: Full / Half (All Bldgs)",
                  "Cond. / Desir. / Util. (CDU)", "Grade", "Foundation Type", "Exterior Wall", "Cost and Design"):
        text = beside(items, label, edge - 1)
        out[snake(re.sub(r"\((All Bldgs|Bldg 1|CDU)\)", "", label))] = value_of("", text) if text else None
    for label in ("New Owner Date", "Exemptions", "Tiebacks Exist", "Undivided Interest Account", "Total Improvement Value",
                  "Land Value", "Market Value", "Appraised Value", "New Construction Value", "Subject Value At Median :"):
        text = beside(items, label)
        out[snake(label)] = value_of("", text) if text else None
    method = next((t for _, _, t in items if t.startswith("Primary Valuation Method")), "")
    out["primary_valuation_method"] = method.partition(":")[2].strip() or None
    return out


def parse_property(items, card):
    """Adds a page of the property description to card."""
    if general := find(items, "GENERAL CHARACTERISTICS"):
        bottom = find(items, "PROPERTY CHARACTERISTICS")[1] - 5
        top = [i for i in items if general[1] + 5 < i[1] < bottom]
        labels = sorted((x, y, t) for x, y, t in top if t.endswith(":"))
        starts = sorted({round(x) for x, _, _ in labels})
        value_x = min(x for x, y, t in top if t == "Land")
        lines = [t for x, y, t in sorted(top, key=lambda i: i[1]) if x < starts[0] - 5]
        card["ownership"] = lines
        for x, y, label in labels:
            column = [i for i in labels if abs(i[0] - x) < 3]
            below = min((i[1] for i in column if i[1] > y + 2), default=bottom)
            right = min((s for s in starts if s > x + 3), default=value_x) - 2
            cells = [(cy, cx, t) for cx, cy, t in top if x < cx < right and y - 2 < cy < below - 2 and t != label]
            text = " ".join(t for _, _, t in sorted(cells))
            card[snake(label)] = re.sub(r"(?<=\w)- (?=[A-Z])", "-", text) or None  # "Single- Family"
        appraised = find(top, "Appraised")[0]
        card["value_summary"] = {}
        for x, y, label in top:
            if abs(x - value_x) < 2 and any(abs(cy - y) < 2 and t.startswith("$") for _, cy, t in top):
                cells = [(cx, value_of("", t)) for cx, cy, t in top if abs(cy - y) < 2 and cx > x + 5]
                card["value_summary"][snake(label)] = {
                    "market" if cx < appraised - 6 else "appraised": v for cx, v in cells}
        card["value_note"] = " ".join(t for _, x, t in sorted((y, x, t) for x, y, t in top) if x >= value_x - 1
                                      and y_after(top, "Total", t)) or None
        parse_characteristics(items, bottom, card)
    parse_land_lines(items, card)
    parse_improvements(items, card)
    parse_extra_features(items, card)


def y_after(items, label, text):
    return any(t == text and y > find(items, label)[1] + 3 for _, y, t in items)


def parse_characteristics(items, top, card):
    end = min([y for _, y, t in items if t in ("LAND LINES", "IMPROVEMENTS")], default=9999) - 5  # condos have no land
    rows = [i for i in items if top < i[1] < end]
    permits, sales = next(x for x, _, t in rows if t.startswith("There are no recorded permits")) if any(
        t.startswith("There are no recorded permits") for _, _, t in rows) else None, find(rows, "Date Of Sale")
    left = find(rows, "Parcel Type")
    if left:
        values = [x for x, y, t in rows if abs(y - left[1]) < 2 and x > left[0]]
        card["characteristics"] = {}
        for x, y, label in rows:
            if abs(x - left[0]) < 2 and y >= left[1] - 1 and values:
                card["characteristics"][snake(label)] = next(
                    (t for cx, cy, t in rows if abs(cy - y) < 2 and abs(cx - min(values)) < 3), None)
    sales_x = next(x for x, _, t in rows if t.startswith("SALES HISTORY"))
    card["sales_history"] = []
    if sales:
        heads = {t: x for x, y, t in rows if abs(y - sales[1]) < 2 and x >= sales_x}
        keys = {"Date Of Sale": "sale_date", "Clerk ID": "clerk_id", "Sale Price": "sale_price",
                "Adj. Sales Price": "adj_sale_price", "Src": "source", "Vld": "validity", "Conf": "confidential", "Notes": "notes"}
        for x, y, t in sorted(rows, key=lambda i: i[1]):
            if x >= sales_x and y > sales[1] + 5:
                name = min(heads, key=lambda h: abs(heads[h] + width(h) / 2 - x - width(t) / 2)) if x < heads["Notes"] - 4 else "Notes"
                if name == "Date Of Sale":
                    card["sales_history"].append({})
                if card["sales_history"]:
                    sale = card["sales_history"][-1]
                    key = keys[name]
                    sale[key] = f"{sale[key]} {t}" if key in sale else t if key == "clerk_id" else value_of("", t)
    if permits is None:
        mid = next(x for x, _, t in rows if t.startswith("BUILDING PERMIT HISTORY"))
        split = (left[0] + 160) if left else mid - 20
        text = [t for y, x, t in sorted((y, x, t) for x, y, t in rows) if split < x < sales_x - 2]
        card["building_permits"] = [t for t in text if "PERMIT HISTORY" not in t and not re.match(r"\( ?\d{4} - ", t)]
    else:
        card["building_permits"] = []


def table(items, top, bottom, anchor):
    """Rows of a table whose headings may take two lines: [{heading: text}], placed by the middle of
    each cell. anchor is the left column, which has a number in every row."""
    heads = []  # [middle, text]
    for x, y, t in sorted((i for i in items if top < i[1] < bottom), key=lambda i: i[1]):
        middle = x + width(t) / 2
        near = [h for h in heads if abs(h[0] - middle) < 9]
        if near:
            near[0][1] += " " + t
        else:
            heads.append([middle, t])
    return heads


def parse_land_lines(items, card):
    title = find(items, "LAND LINES")
    head = title and next(((x, y) for x, y, t in sorted(items, key=lambda i: i[1]) if t == "LINE" and y > title[1]), None)
    if not head:
        return
    end = min([y for _, y, t in items if t in ("IMPROVEMENTS", "EXTRA FEATURES") and y > head[1]], default=9999)
    heads = table(items, head[1] - 12, head[1] + 3, "LINE")
    card["land_lines"] = []
    for x, y, t in sorted((i for i in items if head[1] + 5 < i[1] < end - 3), key=lambda i: (round(i[1]), i[0])):
        if abs(x + width(t) / 2 - heads_at(heads, "LINE")) < 6 and t.isdigit():
            card["land_lines"].append({"line": int(t)})
        elif card["land_lines"]:
            key = snake(min(heads, key=lambda h: abs(h[0] - x - width(t) / 2))[1]).replace("inlf_", "influence_")
            row = card["land_lines"][-1]
            row[key] = f"{row[key]} {t}" if key in row else value_of(key, t)


def heads_at(heads, name):
    return next(at for at, text in heads if text == name)


def parse_improvements(items, card):
    """Buildings: a line of facts, two lists beside it, and the appraiser's notes under it."""
    head = find(items, "BLDG")
    fixtures = find(items, "FIXTURES")
    if not head or not fixtures or not find(items, "ACTUAL"):
        return
    end = min([y for _, y, t in items if t == "EXTRA FEATURES" or t.startswith("Building sketches")], default=9999)
    body = [i for i in items if fixtures[1] + 3 < i[1] < end - 3]
    columns = {t: next(x for x, y, h in items if h == t and y > head[1] - 3) + width(t) / 2
               for t in ("ACTUAL", "EFFECTIVE", "REMODEL", "% CMP", "STYLE", "LIVING")}
    elements, values = element_columns(items, body, fixtures)
    starts = sorted(y for x, y, t in body if x < columns["ACTUAL"] - 20 and t.isdigit() and len(t) < 3 and x < head[0] + 15)
    for n, y0 in enumerate(starts):
        y1 = starts[n + 1] if n + 1 < len(starts) else end
        rows = sorted((y, x, t) for x, y, t in body if y0 - 2 < y < y1 - 2)
        number_ = next(int(t) for y, x, t in rows if t.isdigit() and x < head[0] + 15)
        building = {"building": number_, "elements": [], "fixtures": {}, "notes": None}
        notes = find(items_of(rows), "BUILDING NOTES")
        for y, x, t in rows:
            if x < elements - 3:
                if abs(y - y0) < 2 and x > head[0] + 15:
                    name = min(columns, key=lambda c: abs(columns[c] - x - width(t) / 2))
                    building[{"ACTUAL": "year_built", "EFFECTIVE": "effective_year_built", "REMODEL": "year_remodeled",
                              "% CMP": "pct_complete", "STYLE": "style", "LIVING": "living_area"}[name]] = value_of("", t)
                elif notes and y > notes[1] + 3:
                    building["notes"] = f"{building['notes']} {t}" if building["notes"] else t
            elif x < fixtures_x(body, fixtures) - 3:
                if x < values - 3:
                    building["elements"].append([t, None])
                elif building["elements"]:
                    last = building["elements"][-1]
                    last[1] = f"{last[1]} {t}" if last[1] else t
            elif ":" in t or not re.fullmatch(r"[\d,.]+", t):
                building["fixtures"][t] = next((value_of("", c) for cy, cx, c in rows if abs(cy - y) < 2 and cx > x), None)
        building["elements"] = [{"element": a, "value": b} for a, b in building["elements"]]
        card.setdefault("buildings", []).append(building)


def items_of(rows):
    return [(x, y, t) for y, x, t in rows]


def fixtures_x(body, fixtures):
    return min((x for x, _, t in body if x > fixtures[0] - 60 and re.search("[A-Za-z]", t) and ":" in t), default=fixtures[0] - 30)


def element_columns(items, body, fixtures):
    """Left edges of the element names and of their values."""
    names = [x for x, _, t in body if re.match(r"(Foundation Type|Exterior Wall|Heating / AC|Cond / Desir|Physical Cond|Grade Adj)", t)]
    left = min(names, default=fixtures[0] - 240)
    right = [x for x, y, t in body if left + 60 < x < fixtures_x(body, fixtures) - 3]
    return left, min(right, default=left + 100)


def parse_extra_features(items, card):
    grade = next(((x, y) for x, y, t in items if t == "GRADE" and any(t2 == "LENGTH" and abs(y2 - y) < 3 for _, y2, t2 in items)), None)
    if not grade:
        return
    heads = [h for h in table(items, grade[1] - 21, grade[1] + 3, "LINE") if h[1] != "EXTRA FEATURES"]
    end = min([y for _, y, t in items if t.startswith("Building sketches")], default=9999)
    notes = heads_at(heads, "NOTES")
    value_right = next(at for at, t in heads if t.endswith("VALUE")) + 16
    line_x = heads_at(heads, "LINE")
    features = card.setdefault("extra_features_lines", [])
    fresh = False
    for x, y, t in sorted((i for i in items if grade[1] + 5 < i[1] < end - 3), key=lambda i: (round(i[1]), i[0])):
        if abs(x + width(t) / 2 - line_x) < 7 and t.isdigit():
            features.append({"line": int(t)})
            fresh = True
        elif fresh:
            if x < grade[0] - 6 and x > line_x + 5:
                key = "description"
            elif x > value_right:
                key = "notes"
            else:
                key = snake(min((h for h in heads if h[1] not in ("NOTES", "DESCRIPTION")), key=lambda h: abs(h[0] - x - width(t) / 2))[1])
            row = features[-1]
            row[key] = f"{row[key]} {t}" if key in row else value_of(key, t)


# ---- comp grids ----

def parse_grid(items):
    """An equity or sales grid -> columns."""
    top = find(items, "Subject")[1]
    end = min([y for x, y, t in items if y > top and t.startswith(("Equity Information", "Comparable sales are", "Subject Noticed"))])
    heads = sorted((x, "subject" if t == "Subject" else "comp_" + t.split("#")[1].strip())
                   for x, y, t in items if abs(y - top) < 2 and re.match(r"Subject|Comparable", t))
    left = min(x for x, y, t in items if t == "Account")
    body = [i for i in items if top + 5 < i[1] < end - 3]
    labels = sorted((y, t) for x, y, t in body if x < left + 4)
    columns = {name: {} for _, name in heads}
    cells = {}
    for x, y, t in sorted(body, key=lambda i: (round(i[1]), i[0])):
        if x >= left + 4:
            label = [t2 for y2, t2 in labels if y2 <= y + 2][-1]
            name = [n for at, n in heads if at <= x + 3][-1]
            cells.setdefault((name, label), []).append(t)
    for (name, label), texts in cells.items():
        keys, text = GRID_ROWS.get(label, snake(label)).split(), " ".join(texts)
        parts = text.rsplit(" / ", 1) if len(keys) == 2 else [text]
        if label == "Noticed Land Value" and text.endswith("*"):
            columns[name]["land_influence"] = True
        for key, part in zip(keys, parts if len(parts) == len(keys) else [text]):
            columns[name][key] = value_of(key, part)
    return {name: c for name, c in columns.items() if c.get("prop_id")}


def after_label(items, label):
    at = next(((x, y, t) for x, y, t in items if t.startswith(label)), None)
    if not at:
        return None
    if at[2].partition(":")[2].strip():
        return value_of("", at[2].partition(":")[2])
    cells = sorted((x, t) for x, y, t in items if abs(y - at[1]) < 2 and x > at[0])
    return value_of("", cells[0][1]) if cells else None


def parse_land_equity(items):
    """The equity grid of a vacant lot: a line per property."""
    keys = {"Prop Use Cd": ("property_use", "land_use_code"), "Nbhd": ("neighborhood", "neighborhood_group"),
            "Land": ("land_sqft",), "Noticed": ("land_value",), "$/SF": ("land_value_sqft",), "Small": ("small_lot_adj",),
            "O/R Factor(s)": ("override_factors",), "Site Factor(s)": ("site_factors",), "Base": ("base_units",),
            "Unit": ("unit_type",), "Base Unit": ("base_unit_price",)}
    top = find(items, "Subject Property")[1]
    heads = {}
    for x, y, t in items:
        if t in keys and top - 50 < y < top - 20:
            heads[t] = x + width(t) / 2
    end = min([y for _, y, t in items if t.startswith("Median Base Rate")], default=9999)
    account = re.compile(r"\d{3}-\d{3}-\d{3}-\d{4}")
    starts = sorted((y, x, t) for x, y, t in items if account.fullmatch(t) and top < y < end)
    columns = {}
    for n, (y0, x0, prop) in enumerate(starts):
        y1 = starts[n + 1][0] if n + 1 < len(starts) else end
        column = columns.setdefault("subject" if n == 0 else f"comp_{n}", {"prop_id": prop.replace("-", "")})
        for x, y, t in sorted(items, key=lambda i: (round(i[1]), i[0])):
            if not y0 - 2 < y < y1 - 3 or t == prop or x < x0 - 3 or t == "Comparable Properties":
                continue
            second = y > y0 + 4
            if x < x0 + 60:
                column["situs_address"] = f"{column['situs_address']} {t}" if "situs_address" in column else t
                continue
            names = keys[min(heads, key=lambda h: abs(heads[h] - x - width(t) / 2))]
            key = names[min(second, len(names) - 1)]
            column[key] = value_of(key, t)
    return columns, {"median_base_rate": after_label(items, "Median Base Rate"),
                     "median": {"value": after_label(items, "Subject Land Value At Median")}}


# ---- lists of sales ----

def records_of(items):
    """(headings {text: [x, ...]}, [(number, [(x, y - the record's y, text)])]) of a list."""
    top = find(items, "ACCOUNT")[1]
    heads = {}
    for x, y, t in sorted(items):
        if top - 13 < y < top + 26:
            heads.setdefault(t, []).append(x)
    left = heads["#"][0]
    starts = sorted((y, t) for x, y, t in items if x < left + 5 and y > top + 27 and re.fullmatch(r"S|\d+", t))
    end = min([y for x, y, t in items if y > top + 27 and LIST_END.match(t)], default=9999)
    starts = [s for s in starts if s[0] < end - 3]
    records = []
    for n, (y0, number_) in enumerate(starts):
        y1 = starts[n + 1][0] if n + 1 < len(starts) else end
        if number_ != "S":
            records.append((int(number_), sorted(((x, y - y0, t) for x, y, t in items if y0 - 2 < y < y1 - 3 and x > left + 6),
                                                 key=lambda i: (round(i[1]), i[0]))))
    return heads, records


def pick(edges, x):
    """edges: [(left edge, column)] in order."""
    return [name for at, name in edges if at <= x][-1]


def parse_sales_list(items):
    if not find(items, "ACCOUNT"):
        return []
    h, records = records_of(items)
    src, vld, qlf = h["R"][0], h["V"][0], h["Q"][0]
    built, remodeled, stories = h["YEAR"][0], h["YEAR"][-1], h["T"][0]
    edges = [(0, "account"), (h["ST CLS"][0] - 5, "class"), (h["DATE"][0] - 30, "sale_date"), (src - 4.5, "source"),
             ((src + vld) / 2, "validity"), ((vld + qlf) / 2, "qualified"), (qlf + 4, "sale_price"),
             (h["LAND VAL"][0] - 15, "land"), (built - 8, "year_built"), ((built + remodeled) / 2, "year_remodeled"),
             ((remodeled + stories) / 2, "stories"), (h["GRADE"][0] - 4, "grade"), (h["CDU"][0] - 4, "cdu"),
             (h["C&D ADJ"][0] - 8, "cost_and_design"), (h["SLAB"][0] - 4, "slab"), (h["AREA SF"][0] - 8, "living_area"),
             (h["EXTRA FEATURES"][0] - 9, "extra_features"), (h["N"][-1] - 6, "confidential")]
    out = []
    for number_, cells in records:
        sale = {"number": number_, "prop_id": None, "situs_address": None, "comp_sale": False, "sales": []}
        last = next((y for _, y, t in cells if t.startswith("Time Adj Sale Price")), 999)
        by_line, second = {}, {}
        for x, y, t in cells:
            if y > last - 2:
                if t.startswith("Notes :") or "notes" in sale and re.search("[A-Za-z]", t) and y > last + 2:
                    text = t.removeprefix("Notes :").strip()
                    sale["notes"] = f"{sale['notes']} {text}" if "notes" in sale else text
                continue
            column = pick(edges, x)
            if column in ("sale_date", "source", "validity", "qualified", "sale_price", "confidential"):
                line = next((k for k in by_line if abs(k - y) < 3), y)
                row = by_line.setdefault(line, {})
                if t.endswith("(R)"):
                    row["several_properties"] = True  # sold together at this price
                    t = t.removesuffix("(R)")
                row[column] = value_of(column, t)
            elif column == "account":
                if sale["prop_id"] is None:
                    sale["prop_id"] = value_of("prop_id", t)
                elif t == "(Comp Sale)":
                    sale["comp_sale"] = True
                else:
                    sale["situs_address"] = f"{sale['situs_address']} {t}" if sale["situs_address"] else t
            elif column == "extra_features" or column == "living_area" and re.fullmatch("[A-Z]", t):
                if t.startswith(("$", "(")) and sale.get("extra_features"):
                    sale["extra_features"][-1]["value"] = value_of("", t)
                else:
                    sale.setdefault("extra_features", []).append({"code": t})
            elif column == "class":
                sale["property_use" if y > 3 else "state_class"] = t
            elif column == "land" and re.fullmatch(r"\d{4}/\d{4}", t):  # a wide "built/effective"
                sale["year_built"], sale["effective_year_built"] = map(int, t.split("/"))
            elif column == "land":
                sale["land_value" if "$" in t else "land_sqft"] = value_of("", t.rstrip("*"))
                if t.endswith("*"):
                    sale["land_influence"] = True
            elif y > 3:  # beside another building of the property
                line = next((k for k in second if abs(k - y) < 3), y)
                row = second.setdefault(line, {})
                row[column] = f"{row[column]} {t}" if column in row else value_of(column, t)
            elif column in sale:
                sale[column] = f"{sale[column]} {t}"
            else:
                sale[column] = value_of(column, t)
        sale["sales"] = [by_line[k] for k in sorted(by_line)]
        for row in second.values():
            if "living_area" in row or "grade" in row:
                sale.setdefault("other_buildings", []).append(row)
            else:  # the first building's text goes on
                for key, value in row.items():
                    sale[key] = f"{sale[key]} {value}" if key in sale else value
        for building in [sale, *sale.get("other_buildings", [])]:  # "92 1.35": the code and its factor
            if "cost_and_design" in building:
                code, _, factor = str(building.pop("cost_and_design")).partition(" ")
                building["cost_and_design_code"] = code
                building["cost_and_design_factor"] = value_of("", factor)
        line = " ".join(t for _, t in sorted((x, t) for x, y, t in cells if abs(y - last) < 2))
        if m := re.search(r"Price *(\$[\d,]+).*?Pct Adj *(-? *[\d.]+)", line):
            sale["time_adj_sale_price"], sale["time_adj_pct"] = number(m[1]), number(m[2].replace(" ", ""))
        out.append(sale)
    return out


def parse_land_sales(items):
    if not find(items, "ACCOUNT"):
        return []
    h, records = records_of(items)
    s, v, q = h["S"][0], h["V"][0], h["Q"][0]
    first = [(0, "prop_id"), (h["PARCEL"][0] - 4, "parcel_status"), (h["ST CLS"][0] - 4, "state_class"),
             (h["FACET"][0] - 3, "facet"), (h["ISD"][0] - 3, "isd"), (h["SPECIAL CHAR."][0] - 6, "special_characteristics"),
             (h["SALE ID"][0] - 14, "sale_id"), (h["REL"][0] - 3, "related"), (h["SALE DATE"][0] - 4, "sale_date"),
             (s - 5, "source"), ((s + v) / 2, "validity"), ((v + q) / 2, "qualified"),
             ((q + h["SALE PRICE"][0]) / 2, "sale_price"), (h["TIME ADJ PCT"][0] - 4, "time_adj_pct"),
             (h["TIME ADJ"][0] - 10, "time_adj_sale_price"), (h["SQ FT"][0] - 14, "sqft"), (h["ACREAGE"][0] - 2, "acres"),
             (h["SALE $ / AC"][0] - 5, "price_per_acre"), (h["SALE $ / SF"][0] - 5, "price_per_sqft"), (h["N"][-1] - 4, "confidential")]
    second = [(0, "situs_address"), (h["PARCEL"][0] - 4, "distance"), (h["ST CLS"][0] - 4, "market_area"),
              (h["FACET"][0] - 3, "key_map"), (h["ISD"][0] - 3, "neighborhood"), (h["SPECIAL CHAR."][0] - 6, "neighborhood_group")]
    title = " ".join(t for x, y, t in sorted(items, key=lambda i: (round(i[1]), i[0])) if y < 72)
    name = "distance" if "DISTANCE" in title else "neighborhood_group" if "NEIGHBORHOOD GROUP" in title else "neighborhood"
    out = []
    for number_, cells in records:
        sale = {"list": name, "number": number_}
        for x, y, t in cells:
            key = pick(first if y < 6 else second, x)
            if key == "sale_price" and t.endswith("*"):
                sale["land_influence"] = True
                t = t.rstrip("* ")
            sale[key] = f"{sale[key]} {t}" if key in sale else value_of(key, t)
        out.append(sale)
    return out


# ---- calculations ----

def parse_adjustments(items):
    """(comp's account, its calculation) of an adjustment page."""
    account = re.search(r"COMPARABLE ACCOUNT : ([\d-]+)", page_text(items))[1].replace("-", "")
    left = min(x for x, y, t in items if t == "Type")
    lump = next(y for x, y, t in items if t.startswith("Lump Sum Adjustment"))
    end = find(items, "EXTRA FEATURES VALUE CALCULATION")[1]
    out = {}
    names = {"factor": ("comp_value", "comp_factor", "subject_factor", "new_value", "adj"),
             "Size": ("subject", "comp", "adj_per_sqft", "adj"), "": ("subject", "comp", "adj")}
    for x, y, label in sorted((i for i in items if i[1] < end), key=lambda i: i[1]):
        cells = [value_of("", t) for cx, t in sorted((cx, t) for cx, cy, t in items if abs(cy - y) < 2 and cx > left + 3)]
        if abs(x - left) > 2 or label in ("Type", "Adj") or "Lump Sum Adjustment" in label or not cells:
            continue
        key = snake(label)
        if label == "Sub Area Difference":
            out[key] = {"adj": cells[-1]}
        elif label in ("Size", "Land", "Extra Features", "Other Improvements", "Lump Sum"):
            out[key] = dict(zip(names.get(label, names[""]), cells))
        else:
            target = out.setdefault("lump_sum_factors", {}) if y > lump else out
            target[key] = dict(zip(names["factor"], cells))
    out["net_adj"] = after_label(items, "Net Adjustment Including Land")
    out["gross_adj"] = after_label(items, "Absolute Gross Adjustment")
    features = []
    comp_x = next(x for x, y, t in items if t.startswith("Comparable Account"))
    head = max((y for x, y, t in items if t == "Condition"), default=9999)
    total = min([y for x, y, t in items if t.startswith(("Extra Features Value :", "ADJUSTED "))])
    middle = min((x for x, y, t in items if t == "Description" and x > left + 100), default=comp_x - 50)
    columns = [x for x, y, t in items if t == "Built" and x > middle]
    for x, y, t in sorted((i for i in items if head + 5 < i[1] < total - 3 and i[0] >= middle - 3), key=lambda i: (round(i[1]), i[0])):
        if t.startswith("No extra features"):
            break
        if x < columns[0] - 5:
            features.append({"description": t})
        elif features:
            key = "value" if "$" in t else "year_built" if re.fullmatch(r"\d{4}", t) else "condition"
            features[-1][key] = value_of("", t)
    out["comp_extra_features"] = features
    return account, out


def parse_cost(items):
    out = {}
    left = min(x for x, y, t in items if t.startswith("Total Cost Factor"))
    for x, y, label in sorted(items, key=lambda i: i[1]):
        cells = [(cx, t) for cx, cy, t in items if abs(cy - y) < 2 and cx > x + 5 and re.fullmatch(r"\$?-?[\d,.]+", t)]
        if y < 80 or not cells or not re.search("[A-Za-z]", label) or label.startswith("*") or re.fullmatch(r"\$?[\d,.]+", label):
            continue
        name = re.sub(r"\(.*?\)|\*|:.*", "", label)
        detail = re.search(r"\(([^)]*)\)", " ".join(t for cx, cy, t in items if abs(cy - y) < 2 and cx < cells[0][0]))
        out[snake(name)] = value_of("", max(cells)[1])
        if detail and name.startswith(("Remodel", "Grade")):
            out[snake(name) + "_name"] = detail[1]
    return out


# ---- checks ----

def check_comps(kind, columns, calculations):
    problems = []
    for name, c in columns.items():
        if name == "subject":
            continue
        base, net, ind = c.get("market_value" if kind == "equity" else "time_adj_sale_price"), c.get("net_adj"), c.get("ind_value")
        if not numbers(base, net, ind):
            problems.append(f"{kind} {name}: could not check")
            continue
        if abs(base + net - ind) > 2:
            problems.append(f"{kind} {name}: {base} + {net} != {ind}")
        if kind == "equity":
            parts = [c.get(k) for k in ("land_adjustment", "building_adjustment", "extra_features_adjustment", "other_imps_adjustment")]
            if not numbers(*parts):
                problems.append(f"equity {name}: could not check the adjustments")
            elif abs(sum(parts) - net) > 3:
                problems.append(f"equity {name}: adjustments add up to {sum(parts)}, not {net}")
            size = columns.get("subject", {}).get("living_area")
            if size and numbers(c.get("ind_value_sqft")) and abs(ind / size - c["ind_value_sqft"]) > 0.011:
                problems.append(f"equity {name}: {ind} / {size} != {c['ind_value_sqft']}")
        detail = c.get("adjustment_calculation")
        if not detail:
            problems.append(f"{kind} {name}: the packet has no adjustment calculation for it")
            continue
        parts = [v.get("adj") for v in detail.values() if isinstance(v, dict) and "adj" in v]
        if not numbers(detail["net_adj"], *parts):
            problems.append(f"{kind} {name}: could not check the adjustment calculation")
        elif abs(sum(parts) - detail["net_adj"]) > 5:
            problems.append(f"{kind} {name}: the calculation adds up to {sum(parts)}, the printed total is {detail['net_adj']}")
        elif abs(detail["net_adj"] - net) > 5:
            problems.append(f"{kind} {name}: the calculation gives {detail['net_adj']}, the grid {net}")
    return problems


def check_equity_median(columns, summary):
    rates = sorted(c["ind_value_sqft"] for n, c in columns.items() if n != "subject" and numbers(c.get("ind_value_sqft")))
    size, median = columns["subject"].get("living_area"), summary["median"]
    if not rates or not size or not numbers(median["value"], median["value_per_sqft"]):
        return ["equity: could not check the median"]
    middle = (rates[(len(rates) - 1) // 2] + rates[len(rates) // 2]) / 2
    if abs(middle - median["value_per_sqft"]) > 0.011:
        return [f"equity: the median of the comps is {middle:.2f}, not {median['value_per_sqft']}"]
    if abs(middle * size - median["value"]) > 51 + 0.006 * size:
        return [f"equity: {middle:.2f} x {size} != {median['value']}"]
    return []


# ---- the packet ----

def parse(reader, ocr=None):
    doc = {**empty_fields(), "sales_comparison": None, "equity_comparison": None, "sales_list": [], "property_card": {},
           "cost_calculation": None}
    checks, pages, dates, kind = [], [], [], "other"
    summary, card, calculations = {}, doc["property_card"], {"SALE": {}, "PROPERTY": {}}
    sales, equity, equity_summary = {}, {}, {}
    for n, page in enumerate(reader.pages, 1):
        items = read_items(page)
        text = page_text(items)
        title = " ".join(text.split("\n")[:10])
        found = next((kind for words, kind in PAGE_TYPES.items() if words in title), None)
        # pages that run over have no title: more property tables, or the codes at the end of a list
        kind = found or ("property_description" if kind == "property_description" and "LINE" in title else "other")
        pages.append({"page": n, "type": kind, "source": "text", "text": text})
        if m := re.search(r"PRINT DATE : (\d+)/(\d+)/(\d{4})", title):
            dates.append(f"{m[3]}-{m[1]:0>2}-{m[2]:0>2}")
        if kind == "evidence_summary":
            doc["property_id"] = re.search(r"ACCOUNT : ([\d-]+)", title)[1].replace("-", "")
            doc["year"] = re.search(r"(\d{4}) APPRAISAL", title)[1]
            summary = parse_evidence_summary(items)
        elif kind == "property_description":
            if "SKETCH LEGEND" in title:
                card["notes"] = text.split("PARCEL NOTES", 1)[-1].strip() if "PARCEL NOTES" in text else None
            elif "SKETCH" not in title:
                parse_property(items, card)
        elif kind == "equity_grid" and "VACANT LAND" in title:
            equity, equity_summary = parse_land_equity(items)
        elif kind == "equity_grid" and find(items, "Subject"):
            equity = parse_grid(items)
            equity_summary = {"median": {"value": after_label(items, "Subject's Market Value at Median"),
                                         "value_per_sqft": after_label(items, "Median Adjusted Market Value PSF")}}
        elif kind == "sales_grid" and find(items, "Subject"):
            sales = parse_grid(items)
            created = re.search(r"evidence was created on (\d+)/(\d+)/(\d{4})", text)
            doc["evidence_created"] = f"{created[3]}-{created[1]:0>2}-{created[2]:0>2}" if created else None
        elif kind == "sales_list":
            doc["sales_list"] += parse_sales_list(items)
        elif kind == "land_sales":
            doc["land_sales"] += parse_land_sales(items)
        elif kind == "adjustments":
            account, calculation = parse_adjustments(items)
            calculations["SALE" if "COMPARABLE SALE" in title else "PROPERTY"][account] = calculation
        elif kind == "cost_calculation":
            doc["cost_calculation"] = parse_cost(items)
        elif kind == "print_error":
            checks.append(f"page {n} holds only an error message of the district's server; what belonged there is missing")

    for name, columns, found in (("sales", sales, calculations["SALE"]), ("equity", equity, calculations["PROPERTY"])):
        for column, c in columns.items():
            if column != "subject" and c["prop_id"] in found:
                c["adjustment_calculation"] = found[c["prop_id"]]
        if "median_base_rate" not in equity_summary or name == "sales":
            checks += check_comps(name, columns, found)
    if equity and "median_base_rate" not in equity_summary:
        checks += check_equity_median(equity, equity_summary)
    if not equity:
        checks.append("equity: the packet has no comps")
    doc["sales_comparison"], doc["equity_comparison"] = as_comparison(sales, {}), as_comparison(equity, equity_summary)

    year = doc.pop("year")
    values = card.get("value_summary", {})
    if summary.get("market_value") != values.get("total", {}).get("market"):
        checks.append(f"the summary prints a market value of {summary.get('market_value')}, "
                      f"the property description {values.get('total', {}).get('market')}")
    if not values.get("total", {}).get("market") and summary.get("market_value"):  # printed as zeros
        values = {"land": {"market": summary["land_value"]}, "improvements": {"market": summary["total_improvement_value"]},
                  "total": {"market": summary["market_value"], "appraised": summary["appraised_value"]}}
    for key, name in (("land", "land_market"), ("improvements", "improvements"), ("extra_features", "extra_features"),
                      ("total", "market_value")):
        if key in values:
            doc["values"][name] = {year: values[key].get("market")}
    if values.get("total", {}).get("appraised") is not None:
        doc["values"]["appraised_value"] = {year: values["total"]["appraised"]}
    area = re.match(r"([\d,.]+) SF ?/ ?([\d,.]+) Acres", card.get("land_area") or "")
    built = str(summary.get("year_built_remodeled") or "").partition("/")[0].strip()
    doc["owner"] = summary.pop("owner")
    doc["submission_date"] = max(dates, default=None)
    doc["subject"].update(
        situs=card.get("situs"), legal_description=card.get("legal"), taxing_units=card.get("jurisdictions"),
        year_built=int(built) if built.isdigit() else None, living_area_sqft=summary.get("total_living_area"),
        land_sqft=number(area[1]) if area else None, legal_acres=number(area[2]) if area else None)
    doc["property_card"] = {**card, **summary}
    doc["checks"], doc["pages"] = checks, pages
    return doc
