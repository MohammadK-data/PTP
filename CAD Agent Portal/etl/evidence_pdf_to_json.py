# /// script
# requires-python = ">=3.9"
# dependencies = ["pypdf>=5"]
# ///
"""Convert Tarrant (TAD), Denton (DCAD) and Montgomery (MCAD) evidence packet PDFs into JSON.

    uv run evidence_pdf_to_json.py <zip | folder | file.pdf> [-o OUT] [--limit N] [--force]

Output (default: an "extracted" folder next to the input):
    OUT/json/<name>.json   one file per packet: parsed fields, comp grids, full page text
    OUT/index.csv          one row per packet

Some packets draw their comp tables as shapes with no text layer. Those pages are
read with OCR (ocr_pages.swift, macOS only). Every comp is checked: base value plus
adjustments must equal the printed indicated value. Failures are listed under
"checks" in the JSON and counted in index.csv.
"""
import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from pypdf import PdfReader

HERE = Path(__file__).resolve().parent
LOOKALIKES = str.maketrans("\u0410\u0412\u0421\u0415\u041d\u041a\u041c\u041e\u0420\u0422\u0425\u0417\u0430\u0441\u0435\u043e\u0440\u0445",
                           "ABCEHKMOPTX3aceopx")
ID_ROWS = {"prop_id", "school_dist", "market_area", "abs_subdv", "state_code"}

# A "line" is a list of (x, word). "tol" is how far left of a column header a word
# may start and still belong to that column, in the same units as x.
TEXT_TOL, OCR_TOL = 2.0, 0.008
OCR_SCALES = (4, 3, 5, 2.5, 3.5)  # render sizes, tried in this order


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
            rows[-1][1].append((x, word.translate(LOOKALIKES)))
        else:
            rows.append((y, [(x, word.translate(LOOKALIKES))]))
    return [sorted(row) for _, row in rows]


def joined(line):
    return " ".join(w for _, w in line)


def number(text):
    """'$-37,083' -> -37083, '1,765' -> 1765; anything else stays a string."""
    if re.fullmatch(r"\$-?\d{1,3}(\.\d{3})+", text):  # OCR read a thousands comma as a dot
        text = text.replace(".", ",")
    t = text.replace("$", "").replace(",", "").strip()
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r"-?\d*\.\d+", t):
        return float(t)
    return text


def snake(label):
    label = label.replace("%", "pct ").replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def parse_grid(lines, tol, carried=None):
    """Parse a 'Subject | Comp 1 | ... | Comp 5' table. Returns None if the page has none.

    carried is the column layout of the page before: a long table continues onto a
    page with no header row.
    """
    for start, line in enumerate(lines):
        words = [w for _, w in line]
        if "Subject" in words and "Comp" in words:
            break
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

    rows, pending, summary_at = [], [], None  # rows: [label, {column: [words]}]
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

    summary = {}
    if summary_at is not None:
        header = " ".join(joined(l) for l in lines[summary_at + 1:summary_at + 3])
        keys = ["value", "value_per_sqft", "sqft", "lot_sqft"]
        if "Value / Sqft" not in header:
            keys.remove("value_per_sqft")
        for l in lines[summary_at + 1:]:
            words = [w for _, w in l]
            if words[0] in ("Average", "Median") and len(words) - 1 == len(keys):
                summary[words[0].lower()] = dict(zip(keys, map(number, words[1:])))
    return columns, summary, (names, xs)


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
            sale_rows = any(k.startswith(("sale_", "adj_sale")) for c in columns.values() for k in c)
            kind = "sales" if sale_rows else "equity"
            if previous and layout == previous[1] and p["type"] == "other":
                kind = previous[0]
            carried = (kind, layout)
            p["type"] = kind + "_grid"
            for column, values in columns.items():
                grids[kind][0].setdefault(column, {}).update(values)
            grids[kind][1].update(summary)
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


def parse_fields(doc, pages):
    text = {}
    for p in pages:
        text.setdefault(p["type"], []).append(p["text"])
    flat = {k: re.sub(r"\s+", " ", " ".join(v)) for k, v in text.items()}

    cover = flat.get("cover", "")
    subject = flat.get("subject", "")
    card = "\n".join(text.get("field_card", []))
    front = "\n".join(text.get("cover", []))
    # The district's own name, not the bare county: "TARRANT" is also a street name.
    everything = re.sub(r"\s+", " ", " ".join(p["text"] for p in pages)).lower()
    doc["county"] = next((county for county, names in (
        ("Denton", ("denton central appraisal district", "dentoncad")),
        ("Tarrant", ("tarrant appraisal district", "tarrant county appraisal district", "tad.org")),
        ("Montgomery", ("montgomery central appraisal district", "montgomery county appraisal", "mcad-tx.org")),
    ) if any(n in everything for n in names)), None)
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
    doc["owner"] = None
    card_lines = [re.split(r"\s{2,}", l.strip()) for l in card.splitlines()]
    for cells, below in zip(card_lines, card_lines[1:] + [[]]):
        if len(cells) > 3 and cells[0] == doc["property_id"] and (cells[3].isdigit() or cells[2] == "Unknown"):
            doc["owner"] = cells[2]
            share = [i for i, c in enumerate(below) if re.fullmatch(r"\d+\.\d{5}", c)]
            if doc["owner"].endswith("&") and share and share[0] > 0:  # the name wraps onto a second line
                doc["owner"] += " " + below[share[0] - 1]
            break
        # some cards print no address beside the property ID
        if len(cells) > 2 and cells[0] == doc["property_id"] and cells[2].isdigit():
            doc["owner"] = cells[1]
            break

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


def run_ocr(data, page_numbers, ocr_bin, scale):
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data)
        tmp.flush()
        out = subprocess.run([ocr_bin, tmp.name, str(scale), *map(str, page_numbers)],
                             capture_output=True, check=True, timeout=600)
    return {int(k): v for k, v in json.loads(out.stdout).items()}


def read_source(container, member):
    if member is None:
        return Path(container).read_bytes()
    with zipfile.ZipFile(container) as z:
        return z.read(member)


def convert(job):
    name, container, member, out, ocr_bin = job
    data = read_source(container, member)
    reader = PdfReader(io.BytesIO(data))

    pages, blank = [], []
    for i, page in enumerate(reader.pages, 1):
        text = page.extract_text(extraction_mode="layout") or ""
        if not text.strip():
            blank.append(i)
        pages.append({"page": i, "source": "text", "text": text.rstrip(), "lines": text_lines(text), "tol": TEXT_TOL})

    member_path = member or str(container)
    doc = {"file": name, "page_count": len(pages),
           "category": "commercial_letter" if "commercial_letters" in member_path else "evidence",
           "ocr_pages": blank if ocr_bin else []}
    ocr = bool(blank and ocr_bin)

    def read(scale):
        if ocr:
            for i, words in run_ocr(data, blank, ocr_bin, scale).items():
                lines = ocr_lines(words)
                pages[i - 1].update(source="ocr", text="\n".join(map(joined, lines)), lines=lines, tol=OCR_TOL)
        return read_grids(pages)

    grids = read(OCR_SCALES[0])
    problems = check_grids(grids, ocr)
    # Comps that do not add up on an OCR page are read again at other sizes. A new
    # reading replaces the old one only if it is for the same property and adds up.
    for scale in OCR_SCALES[1:]:
        if not (ocr and problems):
            break
        again = read(scale)
        still_wrong = check_grids(again, ocr)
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
        p.pop("lines")
        p.pop("tol")
    checks = [message for _, message in problems.values()]
    if blank and not ocr_bin:
        checks.append(f"pages {blank} have no text and OCR is not available")

    parse_fields(doc, pages)
    for kind, (columns, summary) in grids.items():
        comps = [{"comp": int(k.split("_")[1]), **v} for k, v in columns.items() if k != "subject"]
        doc[kind + "_comparison"] = ({"subject": columns.get("subject"), "comps": comps, "summary": summary}
                                     if comps else None)
    facts = {}
    for kind in ("equity", "sales"):
        facts.update(grids[kind][0].get("subject", {}))
    subject = doc["subject"]
    subject["year_built"] = subject["year_built"] or number(str(facts.get("year_blt_eff_yr_blt", "")).split(" /")[0]) or None
    for key, column in (("living_area_sqft", "living_area"), ("land_sqft", "land_sqft")):
        value = facts.get(column)
        subject[key] = subject[key] or (value["value"] if isinstance(value, dict) else value) or None
    doc["checks"] = checks
    doc["pages"] = pages

    out = Path(out)
    (out / "json" / f"{name}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    return index_row(doc)


def index_row(doc):
    def median(kind):
        c = doc[kind + "_comparison"]
        return c["summary"].get("median", {}).get("value") if c else None

    return {"county": doc.get("county"), "file": doc["file"], "category": doc["category"], "property_id": doc["property_id"],
            "owner": doc["owner"], "situs": doc["subject"]["situs"], "submission_date": doc["submission_date"],
            "market_value_2026": doc["values"].get("market_value", {}).get("2026"),
            "sales_comps": len(doc["sales_comparison"]["comps"]) if doc["sales_comparison"] else 0,
            "sales_median_value": median("sales"),
            "equity_comps": len(doc["equity_comparison"]["comps"]) if doc["equity_comparison"] else 0,
            "equity_median_value": median("equity"),
            "pages": doc["page_count"], "ocr_pages": len(doc["ocr_pages"]), "check_failures": len(doc["checks"])}


def find_inputs(source):
    """Yield (output name, container path, zip member or None)."""
    if source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as z:
            for member in z.namelist():
                if member.lower().endswith(".pdf"):
                    yield Path(member).stem, str(source), member
    elif source.is_dir():
        for path in sorted(source.rglob("*.pdf")):
            yield path.stem, str(path), None
    else:
        yield source.stem, str(source), None


def build_ocr(out):
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        print("warning: swiftc not found, pages without a text layer will be skipped", file=sys.stderr)
        return None
    binary, source = out / ".ocr_pages", HERE / "ocr_pages.swift"
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        subprocess.run(["swiftc", "-O", str(source), "-o", str(binary)], check=True)
    return str(binary.resolve())


def show_progress(count, total, failed, seconds):
    """A bar that redraws in place; in a log file, one line every 100 files."""
    live = sys.stdout.isatty()
    if not live and count % 100 and count != total:
        return
    filled = 30 * count // total
    left = int(seconds / count * (total - count))
    line = (f"[{'#' * filled}{'-' * (30 - filled)}] {count}/{total} ({100 * count // total}%)"
            f"  {total - count} left  {int(seconds) // 60}m{int(seconds) % 60:02d}s elapsed"
            f"  ~{left // 60}m{left % 60:02d}s to go" + (f"  {failed} failed" if failed else ""))
    print(f"\r{line}\033[K" if live else line, end="\n" if not live or count == total else "", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="zip of PDFs, folder of PDFs, or one PDF")
    ap.add_argument("-o", "--out", type=Path, help="output folder")
    ap.add_argument("--limit", type=int, help="only the first N files (for trying it out)")
    ap.add_argument("--only", nargs="+", help="only these file names, without .pdf")
    ap.add_argument("--force", action="store_true", help="redo files that already have JSON")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    args = ap.parse_args()

    out = args.out or args.source.parent / "extracted"
    (out / "json").mkdir(parents=True, exist_ok=True)

    inputs = list(find_inputs(args.source))
    names = [n for n, _, _ in inputs]
    if len(names) != len(set(names)):
        sys.exit("two PDFs share a file name; convert those folders separately")
    if args.only:
        inputs = [i for i in inputs if i[0] in args.only]
    inputs = inputs[:args.limit]
    ocr_bin = build_ocr(out)

    def done(name):
        return (out / "json" / f"{name}.json").exists()

    jobs = [(n, c, m, str(out), ocr_bin) for n, c, m in inputs if args.force or not done(n)]
    print(f"{len(inputs)} PDFs, {len(inputs) - len(jobs)} already done, converting {len(jobs)}")

    failed, started = [], time.monotonic()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(convert, job): job[0] for job in jobs}
        for count, future in enumerate(as_completed(futures), 1):
            try:
                future.result()
            except Exception as e:  # one bad PDF must not stop the batch
                failed.append(f"{futures[future]}: {e!r}")
            show_progress(count, len(jobs), len(failed), time.monotonic() - started)

    # The index covers everything in OUT, including files from earlier runs.
    rows = [index_row(json.loads(p.read_text())) for p in sorted((out / "json").glob("*.json"))]
    if rows:
        with (out / "index.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    flagged = sum(1 for r in rows if r["check_failures"])
    print(f"done: {len(rows)} in {out}/index.csv, {flagged} with checks to review, {len(failed)} failed")
    for line in failed:
        print("  FAILED", line)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
