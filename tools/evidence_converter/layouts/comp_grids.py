"""Comp grid packets: Collin.

Homes: only comp grids, one comp to a page (no property card, so no owner is printed).
Land: a sales grid with percentage adjustments. Commercial: a value summary, the property
card and an "Equal & Uniform" grid. The grids for homes and land come from the same
software as Bexar's, so they are read by the same parser.
"""
import re
import statistics
from functools import partial

from layouts import true_automation
from layouts.true_automation import parse_grid, rows_of
from shared.ocr import SCALES
from shared.packet import add_page, as_comparison, empty_fields
from shared.text import number, numbers, page_items, snake

READABLE = re.compile(r"[($\"'•]*([A-Za-z][A-Za-z'’&/.-]+|-?\$?-?[\d,]+([./-][\d,]+)*)[%)\].,:;\"'*]*")
UNIFORM_HEADING = re.compile(r"Comp (\d+)")
UNIFORM_TEXT = {"prop_id", "dba_name", "dba", "economic_unit_pids", "situs_street", "situs_city", "market_area",
                "improvement_class", "improvement_description", "code_for_pct_office_whse_ind_flex"}
UNIFORM_RENAMES = {"value_psf_gba": "ind_value_sqft", "indicated_psf_gba": "ind_value_sqft",
                   "total_appraised_value": "market_value"}


def readable(text):
    """False for a text layer that holds font codes instead of letters."""
    words = text.split()
    return sum(1 for w in words if READABLE.fullmatch(w)) > 0.3 * len(words)


def upright(items, page):
    """Item positions as seen on screen, for pages stored sideways."""
    if page.rotation % 360 != 90:
        return items
    width = float(page.mediabox.width)
    return [(y, width - x, text) for x, y, text in items]


def ocr_items(words, page):
    """OCR words -> items like page_items gives: words that stand close together form one text."""
    width, height = float(page.mediabox.width), float(page.mediabox.height)
    if page.rotation % 180:
        width, height = height, width
    items, end = [], 0
    for x, y, word in words:
        x, y = x * width, (1 - y) * height
        if items and abs(items[-1][1] - y) < 3 and (
                abs(items[-1][0] - x) < 1 or -10 < x - end < 10):  # in a comp column, all words get the column's x
            items[-1] = (*items[-1][:2], f"{items[-1][2]} {word}")
        else:
            items.append((x, y, word))
        end = x + sum(5.6 if c.isupper() else 4.4 for c in word)  # about the word's width in these grids
    return items


def page_type(text):
    flat = " ".join(text.split())
    if "SUBJECT PROPERTY SUMMARY" in flat:
        return "uniform_summary"
    if re.search(r"GENERAL PROPERTY|PSF GBA|Per SFT GBA|Nbhd \(Mkt Group\)", flat) and not re.search(r"Page \| ?\d", flat):
        return "uniform_grid"
    if "Commercial Value Summary" in flat or "##PID:" in flat:
        return "value_summary"
    if re.match(r"(Land Market / |Median Equity Value/SQFT)", flat):
        return "grid_continued"
    kind = true_automation.page_type(text)
    return kind if kind in ("field_card", "sales_grid", "equity_grid") else "other"


def parse_uniform(items, heading):
    """One "Equal & Uniform" page -> (columns, heading). A row is several lines when its label or
    values wrap, and a page can continue the grid without repeating the heading."""
    columns, rows = {}, []
    for x, y, text in sorted(items, key=lambda i: -i[1]):
        if re.fullmatch(r"\d/\d", text):  # page number
            continue
        if not rows or rows[-1][-1][1] - y > 14:
            rows.append([])
        rows[-1].append((x, y, text))
    for row in rows:
        names = {text: x for x, _, text in row if text == "Subject" or UNIFORM_HEADING.fullmatch(text)}
        if "Subject" in names and len(names) > 1:
            heading = [(x, "subject" if t == "Subject" else f"comp_{UNIFORM_HEADING.fullmatch(t)[1]}")
                       for t, x in sorted(names.items(), key=lambda i: i[1])]
            continue
        if not heading:
            continue
        lines, label, values = [], [], {}
        for x, y, text in row:  # words of one line, left to right
            if not lines or lines[-1][0] - y > 2.5:
                lines.append((y, []))
            lines[-1][1].append((x, text))
        for x, text in (cell for _, cells in lines for cell in sorted(cells)):
            column = sum(1 for edge, _ in heading if x >= edge - 3) - 1
            (label if column < 0 else values.setdefault(heading[column][1], [])).append(text)
        key = snake(" ".join(label))
        key = UNIFORM_RENAMES.get(key, key)
        for name, parts in values.items():
            if key:
                text = " ".join(parts)
                columns.setdefault(name, {})[key] = text if key in UNIFORM_TEXT else number(text)
    for column in columns.values():
        if "situs_street" in column:
            column["situs_address"] = " ".join(str(column[k]) for k in ("situs_street", "situs_city") if k in column)
    return columns, heading


def uniform_summary(text):
    """The conclusion the district prints on the first "Equal & Uniform" page."""
    flat, found = " ".join(text.split()), {}
    for key, pattern in (("median_value_per_sqft", r"(?:\$PSF GBA:|MEDIAN VALUE \$PSF NRA:) (\$[\d,.]+)"),
                         ("indicated_value", r"(?:ROUNDED \(SAY\):|INDICATED VALUE \(ROUNDED\):) (\$[\d,.]+)"),
                         ("lowest_per_sqft", r"LOW \$PSF: (\$[\d,.]+)"), ("highest_per_sqft", r"HIGH \$PSF: (\$[\d,.]+)")):
        m = re.search(pattern, flat)
        if m:
            found[key] = number(m[1])
    return found


def check_uniform(comparison):
    problems = []
    for comp in comparison["comps"]:
        base, change = comp.get("total_appraised_value_psf_gba"), comp.get("sum_of_adjustments")
        if change is None:  # income approach
            base, change = comp.get("stabilized_appraised_value_psf_gba"), comp.get("noi_diff_adj_restated_psf_gba")
        total = comp.get("ind_value_sqft")
        if not numbers(base, change, total):
            problems.append(f"uniform comp_{comp['comp']}: could not check (base={base}, adj={change}, ind={total})")
        elif abs(base + change - total) > 0.02:
            problems.append(f"uniform comp_{comp['comp']}: {base} + {change} != {total}")
    printed = comparison["summary"].get("median_value_per_sqft")
    values = [c["ind_value_sqft"] for c in comparison["comps"] if numbers(c.get("ind_value_sqft"))]
    if not numbers(printed) or not values or abs(statistics.median(values) - printed) > 0.02:
        problems.append(f"uniform: median of comps is {statistics.median(values) if values else None}, printed {printed}")
    return problems


def check_land(comparison):
    problems = []
    for comp in comparison["comps"]:
        base, net = comp.get("subtotal_adjusted_sale_price"), str(comp.get("net_adjustment", ""))
        total = comp.get("final_adjusted_sale_price")
        if not numbers(comp.get("sale_price"), base, total) or not re.fullmatch(r"-?[\d.]+%", net):
            problems.append(f"sales comp_{comp['comp']}: could not check (base={base}, net={net}, final={total})")
        elif abs(base * (1 + float(net[:-1]) / 100) - total) > max(2, base * 0.0001):
            problems.append(f"sales comp_{comp['comp']}: {base} + {net} != {total}")
    return problems


def check_medians(comparison):
    """The printed equity medians against the comps read. Even counts: the mean of the middle two."""
    problems = []
    for key, field, slack in (("median_equity_value", "ind_value", 1), ("median_value_per_sqft", "ind_value_sqft", 0.011)):
        values = [c[field] for c in comparison["comps"] if numbers(c.get(field))]
        printed = comparison["summary"].get(key)
        if not numbers(printed) or not values or abs(statistics.median(values) - printed) > slack:
            problems.append(f"equity: {field} median of comps is {statistics.median(values) if values else None}, "
                            f"printed {printed}")
    return problems


def read_card(doc, items):
    """Owner and values from the property card or the commercial value summary."""
    cells = [text for row in rows_of(items) for _, text in row]
    flat = " ".join(cells)
    owner = next((m[1] for m in (re.fullmatch(r"(.+?) IMPROVEMENTS [\d,]+", c) for c in cells) if m), None)
    doc["owner"] = doc["owner"] or owner
    for key, label in (("improvements", r"IMPROVEMENTS"), ("land_market", r"LAND MARKET \+"),
                       ("market_value", "MARKET VALUE ="), ("appraised_value", "APPRAISED VALUE ="),
                       ("assessed_value", "ASSESSED VALUE =")):
        m = re.search(label + r" ([\d,]+)", flat)
        if m:
            doc["values"][key] = {"2026": number(m[1])}
    acres = re.search(r"(?<!EFF\. )ACRES: ([\d.]+)", flat)
    if acres:
        doc["subject"]["legal_acres"] = float(acres[1])


def parse(reader, ocr=None):
    """reader: pypdf PdfReader. ocr(page_numbers, scale) -> {page: [(x, y, word)]}, for pages without
    usable text. A scanned grid that does not add up is read again at another size; the best reading stays."""
    best = None
    for scale in SCALES if ocr else SCALES[:1]:
        doc = parse_once(reader, ocr and partial(ocr, scale=scale))
        if best is None or len(doc["checks"]) < len(best["checks"]):
            best = doc
        if not doc["checks"] or not any(p["source"] == "ocr" and p["type"].endswith("_grid") for p in doc["pages"]):
            break
    return best


def parse_once(reader, ocr):
    pages, raw = [], []
    for i, page in enumerate(reader.pages, 1):
        text, items = page_items(page)
        items = upright(items, page) if readable(text) else []
        raw.append(items)
        pages.append({"page": i, "type": page_type(text) if items else "other", "source": "text",
                      "text": "\n".join("    ".join(t for _, t in cells) for cells in rows_of(items))})

    doc = {**empty_fields(), "sales_history": []}
    unread = [p["page"] for p, items in zip(pages, raw) if not items]
    if unread and ocr:
        for n, words in ocr(unread).items():
            if words:
                items = raw[n - 1] = ocr_items(words, reader.pages[n - 1])
                text = "\n".join(" ".join(t for _, t in cells) for cells in rows_of(items))
                pages[n - 1].update(source="ocr", text=text, type=page_type(text))
                doc["ocr_pages"].append(n)

    subject = doc["subject"]
    subject.update(geo_id=None, neighborhood=None)
    grids, uniform, heading = {"sales": [], "equity": []}, {"columns": {}, "summary": {}}, None
    last = None  # the grid a page without a heading continues
    for p, items in zip(pages, raw):
        kind = p["type"]
        if kind in ("sales_grid", "equity_grid"):
            title = re.search(r"Comp (?:Sales|Equity) \d{4} Grid - .*?(\d\d/\d\d/\d{4})", p["text"])
            doc["submission_date"] = doc["submission_date"] or (title and title[1])
            grid = parse_grid(items)
            if grid:
                add_page(grids[kind.split("_")[0]], *grid)
                last = grids[kind.split("_")[0]][-1]
        elif kind == "grid_continued" and last:
            for cells in rows_of(items):
                key = snake(cells[0][1])
                if len(cells) > 1 and key == "median_equity_value_sqft":
                    last["summary"]["median_value_per_sqft"] = number(cells[1][1])
                elif len(cells) > 1:
                    last["columns"]["subject"][key] = number(cells[1][1])
        elif kind == "uniform_summary":
            uniform["summary"].update(uniform_summary(p["text"]))
        elif kind == "uniform_grid":
            columns, heading = parse_uniform(items, heading)
            for name, values in columns.items():
                uniform["columns"].setdefault(name, {}).update(values)
        elif kind == "field_card":
            read_card(doc, items)

    checks = []
    for kind, found in grids.items():
        for grid in found:
            for column in grid["columns"].values():
                if "sub_class" in column:  # Collin prints one class
                    column["class"] = column.pop("sub_class")
        comparisons = [c for c in (as_comparison(g["columns"], g["summary"]) for g in found) if c]
        doc[kind + "_comparison"] = comparisons[0] if comparisons else None
        if len(comparisons) > 1:
            doc[kind + "_other_comparisons"] = comparisons[1:]
        for comparison in comparisons:
            if any("final_adjusted_sale_price" in c for c in comparison["comps"]):
                checks += check_land(comparison)
            else:
                checks += true_automation.check(kind, comparison)
                checks += check_medians(comparison) if kind == "equity" else []
    comparison = as_comparison(uniform["columns"], uniform["summary"])
    if comparison:
        checks += check_uniform(comparison)
        doc["equity_comparison"] = doc["equity_comparison"] or comparison

    if any(p["type"].endswith("_grid") for p in pages) and not (doc["sales_comparison"] or doc["equity_comparison"]):
        checks.append("a page looks like a comp grid but no comps were read")

    for kind in ("equity", "sales"):
        found = (doc[kind + "_comparison"] or {}).get("subject") or {}
        doc["property_id"] = doc["property_id"] or found.get("prop_id")
        for key, name in (("situs", "situs_address"), ("geo_id", "geo_id"), ("neighborhood", "neighborhood"),
                          ("year_built", "actual_year_built"), ("living_area_sqft", "living_area"),
                          ("living_area_sqft", "improvement_sft_gba"), ("living_area_sqft", "improvement_gba"),
                          ("year_built", "year_built"), ("land_sqft", "total_land_sqft"),
                          ("land_sqft", "land_size_useable"), ("legal_acres", "total_land_acres")):
            subject[key] = subject[key] or found.get(name)
        if "market_value" not in doc["values"] and numbers(found.get("market_value")):
            doc["values"]["market_value"] = {"2026": found["market_value"]}
    doc["checks"] = checks
    doc["pages"] = pages
    return doc
