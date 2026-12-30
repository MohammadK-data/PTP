"""Residential comp reports: Dallas.

Up to three pages in any order: a sales summary (three comps and their weighted average),
the adjustments behind it, and an equity grid with up to seven comps. No cover, no property
card, so no owner is printed. Some properties have the equity grid only. A few packets start
with the pages of another property; the packet's own pages come last.
"""
import re

from shared.packet import as_comparison, empty_fields
from shared.text import drawn_items, number, numbers, snake

RENAMES = {"account": "prop_id", "property_address": "situs_address", "address": "situs_address",
           "sale_amt": "sale_price", "psf": "price_per_sqft", "adj": "net_adj", "adj_sale_amt": "ind_value",
           "adj_psf": "ind_value_sqft", "pct_weight": "weight_pct", "total_adjustments": "net_adj",
           "adjusted_market": "ind_value"}
TEXT_ROWS = {"prop_id", "situs_address", "building_number", "unit_number", "comp_code", "neighborhood",
             "bc_loc_factor", "land_base_price", "sale_date"}
HEADER = ("Address", "Account #", "Tax Obj ID", "Value", "Method", "Reval Year")
WRAPPED_LABELS = ("$/SF", "Improvement")  # second lines, of "Total Living Area" and "Additional"
EQUITY_LEFT, EQUITY_STEP = 84.2, 60.75  # subject, comp 1, diff 1, comp 2, diff 2, ...
ADJUSTMENT_COLUMNS = {210: "subject", 325: "comp_1", 398: "adjust_1", 500: "comp_2", 579: "adjust_2",
                      687: "comp_3", 760: "adjust_3"}  # right edges


def value_of(key, text):
    if text == "N/A":
        return None
    if key in TEXT_ROWS:
        return text
    text = re.sub(r"^\((\$?)([\d,.]+)\)$", r"\1-\2", text)  # ($5,544)
    return number(text[:-1] if re.fullmatch(r"-?[\d.]+%", text) else text)


def page_type(text):
    if "Sales Summary" in text:
        return "sales_summary"
    if "SALES COMPS ADJUSTMENTS" in text:
        return "sales_grid"
    if "Residential Equity Comp Adjustments" in text:
        return "equity_grid"
    return "other"


def rows_of(items):
    """[(label, [(x, text)])] from the top down. A cell belongs to the row whose label is beside or
    above it, as cells can wrap; so can labels ("Total Living Area / $/SF")."""
    left = min(x for x, _, _ in items)
    ordered = sorted(items, key=lambda i: (-round(i[1]), i[0]))
    rows = []  # [y, label, cells]
    for x, y, text in ordered:
        if x < left + 5 and text in WRAPPED_LABELS:
            rows[-1][1] += " " + text
        elif x < left + 5:
            rows.append([y, text, []])
    for x, y, text in ordered:
        above = [row for row in rows if row[0] >= y - 2]
        if x >= left + 5 and above:
            above[-1][2].append((x, text))
    return [(label, cells) for _, label, cells in rows]


def parse_summary(items):
    """The sales summary -> (header fields, comps, conclusion)."""
    heads = sorted((x, y, *m.groups()) for x, y, text in items if (m := re.fullmatch(r"Comp (\d) *(\w*)", text)))
    panel = next(x for x, _, text in items if text == "Living Area Square Footage") - 5
    top = heads[0][1]
    header = {}
    for at, line, label in items:
        if line > top + 5 and label in HEADER:  # its value is the next text on the line
            beside = min(((x, text) for x, y, text in items if abs(y - line) < 4 and x > at), default=(0, None))[1]
            header[snake(label)] = None if beside in HEADER else beside
    comps = {f"comp_{number}": {"selection": how} if how else {} for _, _, number, how in heads}
    for label, cells in rows_of([i for i in items if i[0] < panel and i[1] < top - 5]):
        key = RENAMES.get(snake(label), snake(label))
        for x, text in cells:
            comps["comp_" + [n for at, _, n, _ in heads if at <= x + 2][-1]][key] = value_of(key, text)
    right = sorted((i for i in items if i[0] >= panel), key=lambda i: -i[1])
    texts = [t for _, _, t in right]

    def below(label):
        return number(re.sub(r"\.00$", "", texts[texts.index(label) + 1]))

    mark = next((y for _, y, t in right if t == "X"), None)
    chosen = mark and min((abs(y - mark), t) for _, y, t in right if t in ("Wgt Avg Market", "Override"))[1]
    conclusion = {"living_area": below("Living Area Square Footage"),
                  "weighted_avg_adj_psf": below("Wgt Avg Adj Market PSF"),
                  "weighted_avg_market_value": below("Wgt Avg Market Value"),
                  "override_value": below("Override Value"), "value_application": chosen}
    conclusion["indicated_value"] = conclusion["override_value" if chosen == "Override" else "weighted_avg_market_value"]
    return header, {name: comp for name, comp in comps.items() if comp.get("prop_id")}, conclusion


def parse_adjustments(items):
    """The adjustments page -> columns. Cells are aligned right, so a column is found by its right edge."""
    top = next(y for _, y, text in items if text == "SUBJECT")
    columns = {}
    for label, cells in rows_of([i for i in items if i[1] < top - 5]):
        key = RENAMES.get(snake(label), snake(label))
        for x, text in cells:
            end = x + sum(5.6 if c.isalpha() else 2.2 if c in " ,.-/" else 4.45 for c in text)
            edges = [e for e, name in ADJUSTMENT_COLUMNS.items() if key != "situs_address" or "adjust" not in name]
            name = ADJUSTMENT_COLUMNS[min(edges, key=lambda e: abs(e - end))]
            if name.startswith("adjust"):
                comp = columns.setdefault("comp_" + name[-1], {})
                if key == "adj_total":
                    comp[key] = value_of(key, text)
                else:
                    comp[key] = {"value": comp.get(key), "adj": value_of(key, text)}
            else:
                columns.setdefault(name, {})[key] = value_of(key, text)
    return columns


def parse_equity(items):
    top = next(y for _, y, text in items if text == "Desc")
    columns, seen = {}, set()
    for label, cells in rows_of([i for i in items if i[1] < top - 5]):
        key = RENAMES.get(snake(label), snake(label))
        again = key in seen  # the second "Living Area" row: the difference in size, and what it is worth
        seen.add(key)
        texts = {}
        for x, text in cells:
            texts.setdefault(round((x - EQUITY_LEFT) / EQUITY_STEP), []).append(text)
        for n, words in texts.items():
            name = "subject" if n == 0 else f"comp_{(n + 1) // 2}"
            column, text = columns.setdefault(name, {}), " ".join(words)
            at = key if not again else "living_area_rate" if n == 0 else "living_area_difference"
            if text.endswith(" - FLAT"):  # valued at a flat amount
                text = text.removesuffix(" - FLAT")
                column[at + "_flat"] = True
            if n and n % 2 == 0:
                column[at] = value_of(at, text) if at == "net_adj" else {
                    "value": column.get(at), "adj": value_of(at, text)}
            else:
                column[at] = value_of(at, text)
    return {name: column for name, column in columns.items() if name == "subject" or column.get("situs_address")}


def adjustments(comp):
    return [v["adj"] for v in comp.values() if isinstance(v, dict)]


def check_sales(comps, details, conclusion):
    problems = []
    for name, c in comps.items():
        price, net, ind, size = (c.get(k) for k in ("sale_price", "net_adj", "ind_value", "living_area"))
        if not numbers(price, net, ind, size):
            problems.append(f"sales {name}: could not check")
            continue
        if abs(price + net - ind) > 2:
            problems.append(f"sales {name}: {price} + {net} != {ind}")
        if size and abs(ind / size - c["ind_value_sqft"]) > 0.011:
            problems.append(f"sales {name}: {ind} / {size} != {c['ind_value_sqft']}")
        detail = details.get(c["prop_id"])
        if details and not detail:
            problems.append(f"sales {name}: {c['prop_id']} is not on the adjustments page")
        elif detail:
            parts, total = adjustments(detail), detail.get("adj_total")
            if not numbers(total, *parts):
                problems.append(f"sales {name}: could not check the adjustments")
            elif abs(sum(parts) - total) > 5:  # so printed: the report itself is inconsistent
                problems.append(f"sales {name}: the listed adjustments add up to {sum(parts)}, the printed total is {total}")
            if numbers(total) and abs(total - net) > 5:
                problems.append(f"sales {name}: adjustments page totals {total}, the summary {net}")
    weights = [c.get("weight_pct") for c in comps.values()]
    rates = [c.get("ind_value_sqft") for c in comps.values()]
    average, value = conclusion["weighted_avg_adj_psf"], conclusion["weighted_avg_market_value"]
    if numbers(average, value, *weights, *rates) and sum(weights):
        if abs(sum(w * r for w, r in zip(weights, rates)) / sum(weights) - average) > 0.02 + 0.01 * max(rates):
            problems.append(f"sales: the weighted average is not {average}")
        if abs(average * conclusion["living_area"] - value) > 0.005 * conclusion["living_area"] + 10:
            problems.append(f"sales: {average} x {conclusion['living_area']} != {value}")
    else:
        problems.append("sales: could not check the weighted average")
    return problems


def check_equity(columns):
    problems = []
    for name, c in columns.items():
        if name == "subject":
            continue
        market, net, ind, parts = c.get("market_value"), c.get("net_adj"), c.get("ind_value"), adjustments(c)
        if not numbers(market, net, ind, *parts):
            problems.append(f"equity {name}: could not check")
        elif abs(market + net - ind) > 2:
            problems.append(f"equity {name}: {market} + {net} != {ind}")
        elif abs(sum(parts) - net) > 10:
            problems.append(f"equity {name}: adjustments add up to {sum(parts)}, not {net}")
    return problems


def read_page(page):
    """(what goes in "pages", the account the page is about, its date, its items)"""
    items = drawn_items(page)
    lines = {}
    for x, y, text in items:
        lines.setdefault(round(y), []).append((x, text))
    text = "\n".join("  ".join(t for _, t in sorted(cells)) for _, cells in sorted(lines.items(), reverse=True))
    kind = page_type(text)
    pattern = {"sales_summary": r"\b(\w{17})\b", "sales_grid": r"ACCOUNT: (\w+)", "equity_grid": r"Account Number: (\w+)"}
    account = re.search(pattern[kind], text)[1] if kind in pattern else None
    date = re.search(r"\b(\d+)/(\d+)/(\d{4})\b", text.split("ACCOUNT")[0].split("Desc")[0])
    return {"type": kind, "source": "text", "text": text}, account, date and f"{date[3]}-{date[1]:0>2}-{date[2]:0>2}", items


def parse(reader, ocr=None):
    doc, checks = {**empty_fields(), "sales_comparison": None, "equity_comparison": None}, []
    pages = [read_page(page) for page in reader.pages]
    account = pages[-1][1]
    own = {}  # page type -> items
    for n, (page, about, _, items) in enumerate(pages, 1):
        if about != account:
            checks.append(f"page {n} is about another property ({about}) and was left out")
        elif page["type"] in own or page["type"] == "other":
            checks.append(f"page {n}: a second or unknown {page['type']} page was left out")
        else:
            own[page["type"]] = items

    header, sales, equity = {}, {}, {}
    details = parse_adjustments(own["sales_grid"]) if "sales_grid" in own else {}
    if "sales_summary" in own:
        header, comps, conclusion = parse_summary(own["sales_summary"])
        by_account = {c.get("prop_id"): c for name, c in details.items() if name != "subject"}  # their order can differ
        sales = {"subject": details.get("subject")}
        for name, comp in comps.items():  # the summary has the full address
            sales[name] = {**by_account.get(comp["prop_id"], {}), **comp}
        doc["sales_comparison"] = as_comparison(sales, conclusion)
        checks += check_sales(comps, by_account, conclusion)
    elif details:
        doc["sales_comparison"] = as_comparison(details, {})
        checks.append("sales: the packet has no sales summary")
    if "equity_grid" in own:
        equity = parse_equity(own["equity_grid"])
        checks += check_equity(equity)
        doc["equity_comparison"] = as_comparison(equity, {})

    subject, about = equity.get("subject", {}), details.get("subject", {})
    doc["property_id"] = account
    doc["submission_date"] = max((date for _, a, date, _ in pages if a == account and date), default=None)
    for key, name in (("market_value", "market_value"), ("improvement_value", "improvements"), ("land_value", "land_market")):
        if subject.get(key) is not None:
            doc["values"][name] = {"2026": subject[key]}
    if header.get("value"):
        value = number(header["value"])
        doc["sales_comparison"]["summary"].update(market_value=value, reval_year=number(header["reval_year"] or ""))
        if doc["values"].setdefault("market_value", {"2026": value})["2026"] != value:
            checks.append(f"the sales summary prints a value of {value}, the equity grid {subject['market_value']}")
    doc["subject"].update(
        situs=header.get("address") or subject.get("situs_address") or about.get("situs_address"),
        living_area_sqft=subject.get("living_area") or about.get("living_area"), year_built=about.get("year_built"))
    doc["checks"] = checks
    doc["pages"] = [{"page": n, **page} for n, (page, *_) in enumerate(pages, 1)]
    return doc
