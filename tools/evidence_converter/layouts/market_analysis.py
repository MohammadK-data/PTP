"""Comparable Market Analysis packets: El Paso.

Two parts, "CMA" (sales) and "EQUITY", each with a summary page, a map and comp grids of
three comps to a page. Owner and submission date are not printed. The net adjustment is
printed without its minus sign, so the sign is taken from the values around it.
"""
import re
import statistics

from shared.packet import as_comparison, empty_fields
from shared.text import lines_of, number, numbers, page_items, snake

RENAMES = {"property_id": "prop_id", "situs": "situs_address", "net_adjustment": "net_adj",
           "indicated_value": "ind_value", "indicated_value_sqft": "ind_value_sqft"}
TEXT_ROWS = {"prop_id", "geo_id", "situs_address", "neighborhood", "abs_subdivision", "sale_date"}
ADJUSTED_ROWS = {"class_adj": "class", "percent_good_adjustment": "pct_good"}  # printed as "R3 / 0"
SUMMARY = re.compile(
    r"Property ID (?P<property_id>\d+) Year (?P<year>\d{4}) Values Market Value (?P<market_value>\S+) "
    r"Land Value (?P<land_value>\S+) Land Value Adj ?(?P<land_value_adj>\$\S+)? "
    r"Additional Features ?(?P<additional_features>\$\S+)? Median (?P<median>\S+) "
    r"Map Details Class (?P<class>.*?) ?Year Built (?P<year_built>\d*) ?Effective Year Built (?P<effective_year_built>\d*) ?"
    r"Living Area \(sq\. ft\.\) (?P<living_area_sqft>[\d,.]*) ?Neighborhood (?P<neighborhood>.*?) ?"
    r"GEO ID (?P<geo_id>.*?) ?Situs (?P<situs>.*?) ?El Paso Central Appraisal District")


def page_type(text):
    if "Comparable Market Analysis" in text:
        return "equity_summary" if text.startswith("EQUITY") else "sales_summary"
    if "Satellite" in text and "Legend" in text:
        return "map"
    if "Subject" in text and "Comp " in text:
        return "sales_grid" if "Sale Price" in text else "equity_grid"
    return "other"


def parse_grid(items):
    """One grid page -> {"subject": {...}, "comp_1": {...}, ...}."""
    heads = [(x, y, text) for x, y, text in items if re.fullmatch(r"Subject|Comp \d+", text)]
    top = heads[0][1]
    # Labels and cells wrap over up to three lines, centred on their row. Lines of one
    # label are closer together (16 pt) than two rows (22 pt).
    labels = []
    for x, y, text in sorted((i for i in items if i[0] < 100 and i[1] < top - 5), key=lambda i: -i[1]):
        if labels and labels[-1][1][-1] - y < 18:
            labels[-1][0].append(text)
            labels[-1][1].append(y)
        else:
            labels.append(([text], [y]))
    rows = [(snake(" ".join(words)), sum(ys) / len(ys)) for words, ys in labels]

    cells = {}
    for x, y, text in sorted((i for i in items if i[0] >= 100 and i[1] < top - 5), key=lambda i: (-i[1], i[0])):
        row = min(rows, key=lambda r: abs(r[1] - y))[0]
        head = min(heads, key=lambda h: abs(h[0] - x))[2]
        cells.setdefault((snake(head), RENAMES.get(row, row)), []).append(text)

    columns = {snake(text): {} for _, _, text in heads}
    for (name, key), words in cells.items():
        column, text = columns[name], " ".join(words)
        if key in ADJUSTED_ROWS and " / " in text:
            value, adjustment = text.rsplit(" / ", 1)
            column[ADJUSTED_ROWS[key]] = number(value)
            column.setdefault("adjustments", {})[ADJUSTED_ROWS[key]] = number(adjustment)
        elif key == "land_value_adj":
            column.setdefault("adjustments", {})["land_value"] = number(text)
        else:
            column[key] = text if key in TEXT_ROWS else number(text.replace("$ ", "$").replace(" sq ft", ""))
    return columns


def check(kind, comparison, printed_median):
    """The printed rows should add up, and the comps should give the printed median."""
    problems = []
    area = (comparison["subject"] or {}).get("living_area")
    for comp in comparison["comps"]:
        label = f"{kind} comp_{comp['comp']}"
        base, net, total = comp.get("sale_price" if kind == "sales" else "market_value"), comp.get("net_adj"), comp.get("ind_value")
        if not numbers(base, net, total):
            problems.append(f"{label}: could not check (base={base}, net={net}, ind={total})")
            continue
        if abs(abs(total - base) - abs(net)) > 2:
            problems.append(f"{label}: {base} to {total} is not the printed adjustment {net}")
        elif total < base:
            net = comp["net_adj"] = -abs(net)
        other = net - sum(v for v in comp.get("adjustments", {}).values() if numbers(v))
        if abs(other) > 2:  # part of the net adjustment has no row of its own
            comp["adjustment_not_printed"] = other
        per_sqft = comp.get("ind_value_sqft")
        if numbers(per_sqft, area) and area and abs(total / area - per_sqft) > 1:
            problems.append(f"{label}: {total} / {area} sqft != {per_sqft}")
    values = [c["ind_value"] for c in comparison["comps"] if numbers(c.get("ind_value"))]
    if values and (not numbers(printed_median) or abs(statistics.median(values) - printed_median) > 1):
        problems.append(f"{kind}: median of the comps is {statistics.median(values)}, printed {printed_median}")
    return problems


def parse(reader, ocr=None):
    doc, pages, checks = empty_fields(), [], []
    summaries, grids = {}, {"sales": {}, "equity": {}}
    kind = None
    for i, page in enumerate(reader.pages, 1):
        text, items = page_items(page)
        flat = " ".join(text.split())
        page_kind = page_type(flat)
        if page_kind.endswith("_summary"):
            kind = page_kind.split("_")[0]
            m = SUMMARY.search(flat)
            if m:
                summaries[kind] = m.groupdict()
            else:
                checks.append(f"page {i}: summary could not be read")
        elif page_kind.endswith("_grid") and kind:
            page_kind = kind + "_grid"  # the last rows can fall on a page of their own
            for name, values in parse_grid(items).items():
                grids[kind].setdefault(name, {}).update(values)
        elif page_kind == "other":
            checks.append(f"page {i}: not recognised")
        pages.append({"page": i, "type": page_kind, "source": "text",
                      "text": "\n".join("    ".join(t for _, t in cells) for _, cells in lines_of(items))})

    facts = summaries.get("sales") or summaries.get("equity") or {}
    doc["property_id"] = facts.get("property_id")
    doc["values"] = {key: {facts["year"]: number(facts[key])}
                     for key in ("market_value", "land_value", "additional_features") if facts.get(key)}
    doc["subject"].update({key: facts.get(key) or None for key in ("situs", "geo_id", "neighborhood", "class")})
    doc["subject"].update({key: number(facts.get(key) or "") or None
                           for key in ("year_built", "effective_year_built", "living_area_sqft")})
    for kind, columns in grids.items():
        median = number(summaries[kind]["median"]) if kind in summaries else None
        comparison = as_comparison(columns, {"median": {"value": median}} if median is not None else {})
        doc[kind + "_comparison"] = comparison
        if comparison:
            checks += check(kind, comparison, median)
        elif kind in summaries:
            checks.append(f"{kind}: no comps found")
    doc["checks"] = checks
    doc["pages"] = pages
    return doc
