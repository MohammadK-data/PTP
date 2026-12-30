# /// script
# requires-python = ">=3.9"
# dependencies = ["pypdf>=5"]
# ///
"""Convert CAD evidence packet PDFs into JSON.

    uv run evidence_pdf_to_json.py <zip | folder | file.pdf> [-o OUT] [--limit N] [--force]

Output goes to OUT. By default, input from .../evidence/<county>/ goes to
.../evidence_json/<county>/, and anything else to an "extracted" folder next to it:
    OUT/json/<name>.json   one file per packet: parsed fields, comp grids, full page text
    OUT/index.csv          one row per packet
    OUT/convert.log        what each run did, packet by packet (follow it with: tail -f)

Counties that use the same software print the same packet, so there is one parser per
layout, in layouts/. To add a county, add it to COUNTIES below; it needs a new file in
layouts/ only if its packets look like none of the existing ones.

Every comp is checked against the arithmetic printed in the packet. Failures are listed
under "checks" in the JSON and counted in index.csv.
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import partial
from pathlib import Path

from pypdf import PdfReader

from layouts import appraisal_evidence, comp_grids, market_analysis, quick_ref, sales_summary, true_automation, true_prodigy
from shared import ocr
from shared.progress import Progress

# Each layout has parse(reader, ocr) -> the packet's fields (see shared/packet.py).
# A packet's county comes from its folder or zip name, else from the district's name in its text.
COUNTIES = {
    "Tarrant": (true_prodigy, ("tarrant appraisal district", "tarrant county appraisal district", "tad.org")),
    "Denton": (true_prodigy, ("denton central appraisal district", "dentoncad")),
    "Montgomery": (true_prodigy, ("montgomery central appraisal district", "montgomery county appraisal", "mcad-tx.org")),
    "Rockwall": (true_prodigy, ("rockwall central appraisal", "rockwallcad")),
    "Travis": (true_prodigy, ("travis central appraisal", "traviscad.org")),
    "Fort Bend": (quick_ref, ("fort bend central", "ft bend", "ftbend")),
    "Williamson": (quick_ref, ("williamson central appraisal", "williamson - tx")),
    "Hays": (quick_ref, ("hays central appraisal", "hays - tx")),
    "Bexar": (true_automation, ("bexar central appraisal district",)),
    "Collin": (comp_grids, ("collin central appraisal district", "collincad.org")),
    "Dallas": (sales_summary, ("dallas central appraisal", "dallascad")),
    "Harris": (appraisal_evidence, ("harris central appraisal district", "hcad.org")),
    "El Paso": (market_analysis, ("el paso central appraisal district",)),
}

NOT_EVIDENCE = "not_cad"  # a folder with this in its name, inside a zip, holds our own packets: skipped

# Dallas also exports each report of a packet on its own: X_Equity.pdf repeats a page of X.pdf, and
# X_v2.pdf is the same again. Elsewhere a _v2 can be the better copy, so it is kept.
REPEATS = re.compile(r"(.+?)(_Equity|_Sales Adjustments|_Sales Summary)?(_v2)?")


def is_repeat(stem, stems):
    packet, report, version = REPEATS.fullmatch(stem).groups()
    return bool(report and packet in stems or version and packet + (report or "") in stems)


def find_county(path, reader):
    folder = re.sub(r"[^a-z]", "", path.lower())
    found = {folder.rfind(county.lower().replace(" ", "")): county for county in COUNTIES}
    if max(found) >= 0:  # the name nearest the file wins
        return found[max(found)]
    text = " ".join(" ".join(page.extract_text() or "" for page in reader.pages).split()).lower()
    for county, (_, names) in COUNTIES.items():
        if any(name in text for name in names):
            return county
    raise ValueError("no known county in the folder name or the packet; put it in a folder named after "
                     "its county, or add the county to COUNTIES")


def read_source(container, member):
    if member is None:
        return Path(container).read_bytes()
    with zipfile.ZipFile(container) as z:
        return z.read(member)


def convert(job):
    """Convert one packet; runs in a worker process. Returns a summary for the log."""
    started = time.monotonic()
    name, container, member, out, ocr_bin = job
    pdf = read_source(container, member)
    reader = PdfReader(io.BytesIO(pdf))
    county = find_county(container, reader)
    layout, _ = COUNTIES[county]
    fields = layout.parse(reader, partial(ocr.read_pages, ocr_bin, pdf) if ocr_bin else None)
    fields["ocr_pages"].sort()
    doc = {"file": name, "page_count": len(reader.pages),
           "category": "commercial_letter" if "commercial_letters" in (member or container) else "evidence",
           "county": county, **fields}
    (Path(out) / "json" / f"{name}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    return {"county": county, "pages": doc["page_count"], "ocr_pages": len(doc["ocr_pages"]),
            "checks": doc["checks"], "seconds": time.monotonic() - started}


def index_row(doc):
    def median(kind):
        c = doc[kind + "_comparison"]
        return c["summary"].get("median", {}).get("value") if c else None

    def sales_indicated():  # Rockwall concludes with a weighted mean instead
        summary = (doc["sales_comparison"] or {}).get("summary", {})
        return summary.get("indicated_value", summary.get("weighted_mean", {}).get("value"))

    def per_sqft(kind):  # Bexar prints its medians per square foot
        c = doc[kind + "_comparison"]
        return c["summary"].get("median_value_per_sqft") if c else None

    return {"county": doc.get("county"), "file": doc["file"], "category": doc["category"], "property_id": doc["property_id"],
            "owner": doc["owner"], "situs": doc["subject"]["situs"], "submission_date": doc["submission_date"],
            "market_value_2026": doc["values"].get("market_value", {}).get("2026"),
            "sales_comps": len(doc["sales_comparison"]["comps"]) if doc["sales_comparison"] else 0,
            "sales_median_value": median("sales"),
            "sales_indicated_value": sales_indicated(),
            "equity_comps": len(doc["equity_comparison"]["comps"]) if doc["equity_comparison"] else 0,
            "equity_median_value": median("equity"),
            "sales_median_per_sqft": per_sqft("sales"), "equity_median_per_sqft": per_sqft("equity"),
            "pages": doc["page_count"], "ocr_pages": len(doc["ocr_pages"]), "check_failures": len(doc["checks"])}


def find_inputs(source):
    """Yield (output name, container path, zip member or None). A folder can hold PDFs and zips."""
    if source.is_dir():
        for path in sorted(source.rglob("*")):
            if path.suffix.lower() in (".pdf", ".zip"):
                yield from find_inputs(path)
    elif source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as z:
            members = [m for m in z.namelist() if m.lower().endswith(".pdf") and NOT_EVIDENCE not in m]
            stems = {Path(m).stem for m in members}
            single_reports = any(REPEATS.fullmatch(stem)[2] for stem in stems)
            for member in members:
                if not (single_reports and is_repeat(Path(member).stem, stems)):
                    yield Path(member).stem, str(source), member
    else:
        yield source.stem, str(source), None


def default_out(source):
    for folder in (source, *source.parents):
        if folder.parent.name == "evidence" and folder.is_dir():  # .../evidence/<county>
            return folder.parent.with_name("evidence_json") / folder.name
    return source.parent / "extracted"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="a zip of PDFs, a folder of zips or PDFs, or one PDF")
    ap.add_argument("-o", "--out", type=Path, help="output folder")
    ap.add_argument("--limit", type=int, help="only the first N files (for trying it out)")
    ap.add_argument("--only", nargs="+", help="only these file names, without .pdf")
    ap.add_argument("--force", action="store_true", help="redo files that already have JSON")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    args = ap.parse_args()

    out = args.out or default_out(args.source.resolve())
    (out / "json").mkdir(parents=True, exist_ok=True)

    inputs = list(find_inputs(args.source))
    names = [n for n, _, _ in inputs]
    if len(names) != len(set(names)):
        sys.exit("two PDFs share a file name; convert those folders separately")
    if not inputs:
        sys.exit(f"no PDFs found in {args.source}")
    if args.only:
        inputs = [i for i in inputs if i[0] in args.only]
    inputs = inputs[:args.limit]
    ocr_bin = ocr.build(out)

    def done(name):
        return (out / "json" / f"{name}.json").exists()

    jobs = [(n, c, m, str(out), ocr_bin) for n, c, m in inputs if args.force or not done(n)]
    progress = Progress(out / "convert.log", [job[0] for job in jobs], args.workers)
    progress.say(f"start: {args.source.name}, {len(inputs)} PDFs, {len(inputs) - len(jobs)} already done, "
                 f"converting {len(jobs)}, {args.workers} at a time")

    failed = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(convert, job): job[0] for job in jobs}
        for future in as_completed(futures):
            name = futures[future]
            try:
                result = future.result()
            except Exception as e:  # one bad PDF must not stop the batch
                failed.append(f"{name}: {e!r}")
                progress.finished(name, error=e)
            else:
                progress.finished(name, result)

    progress.say("writing index.csv")
    # The index covers everything in OUT, including files from earlier runs.
    rows = [index_row(json.loads(p.read_text())) for p in sorted((out / "json").glob("*.json"))]
    if rows:
        with (out / "index.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    flagged = sum(1 for r in rows if r["check_failures"])
    progress.say(f"done: {len(rows)} in {out}/index.csv, {flagged} with checks to review, {len(failed)} failed")
    for line in failed:
        print("  FAILED", line)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
