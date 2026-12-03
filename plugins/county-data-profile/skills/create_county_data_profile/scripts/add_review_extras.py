"""Add the review extras to a column-review workspace page:
a notes thread per table, a "Reviewed" check per table (a website file shows a check once all its tables are
reviewed, and its page can mark them all at once), and, on every column, the other tables with a column of the
same name, with one click to copy a decision to all (or the ticked) of them; and a checkbox per column with
"Select all" (the columns the filters show) to set one decision on many columns at once.

add_source_nav.py adds them to every workspace it builds. Run this script only on a workspace built before the
extras existed (2026-12-02); it refuses a page that already has them. Writes the page in place. New db collections: tnotes, reviewed (the page's existing db/user capabilities cover them).

Usage: python3 add_review_extras.py <column-review.html>
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent / "assets"


def replace_once(s, old, new):
    if s.count(old) != 1:
        raise SystemExit(f"expected exactly one {old!r}, found {s.count(old)}")
    return s.replace(old, new)


def apply(s: str) -> str:
    """Return the workspace page source with the extras added. add_source_nav.py calls this on every new workspace."""
    if "function extrasEnhance" in s:
        raise SystemExit("the page already has the review extras")
    if 'id="srcmap"' not in s:
        raise SystemExit("the page has no workspace yet: run add_source_nav.py first")
    css = (HERE / "review_extras.css").read_text()
    js = (HERE / "review_extras.js").read_text()
    s = replace_once(s, '\n<div class="wrap">', f"\n<style>\n{css}</style>\n\n<div class=\"wrap\">")
    s = replace_once(s, "  reviewEnhance(key, p);\n  return p;", "  reviewEnhance(key, p);\n  extrasEnhance(key, p);\n  return p;")
    s = replace_once(s, "  navSync(key);\n", "  navSync(key);\n  extrasShow(key);\n")
    return replace_once(s, "\n<script>\nconst DATA = ", f"\n<script>\n{js}</script>\n\n<script>\nconst DATA = ")


def build(page: pathlib.Path):
    page.write_text(apply(page.read_text()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    build(pathlib.Path(sys.argv[1]))
