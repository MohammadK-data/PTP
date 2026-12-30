"""Turning printed text into values, and reading words with their position on the page."""
import re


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


def numbers(*values):
    return all(isinstance(v, (int, float)) for v in values)


def snake(label):
    """'% Good Adjustment' -> 'pct_good_adjustment'."""
    label = label.replace("%", "pct ").replace("&", "and").replace("#", "number ")
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def page_items(page):
    """(plain text, [(x, y, text)]) with x, y in points, y increasing upwards."""
    items = []

    def visit(text, cm, tm, font, size):
        if text.strip():
            items.append((tm[4] * cm[0] + tm[5] * cm[2] + cm[4],
                          tm[4] * cm[1] + tm[5] * cm[3] + cm[5], " ".join(text.split())))

    return page.extract_text(visitor_text=visit) or "", items


def drawn_items(page, keep_spaces=False):
    """Like page_items, but one item for each piece of text the page draws: page_items joins
    neighbouring cells when they are drawn in one go."""
    items = []

    def visit(operator, operands, cm, tm):
        if operator in (b"Tj", b"TJ"):
            parts = operands[0] if operator == b"TJ" else operands[:1]
            text = "".join(p if isinstance(p, str) else p.decode("latin-1") if isinstance(p, bytes) else "" for p in parts)
            if text.strip():
                items.append((tm[4] * cm[0] + tm[5] * cm[2] + cm[4],
                              tm[4] * cm[1] + tm[5] * cm[3] + cm[5], text if keep_spaces else " ".join(text.split())))

    page.extract_text(visitor_operand_before=visit)
    return items


def lines_of(items):
    """[(y, [(x, text)])] from the top of the page down."""
    lines = []
    for x, y, text in sorted(items, key=lambda i: -i[1]):
        if lines and lines[-1][0] - y < 2.5:
            lines[-1][1].append((x, text))
        else:
            lines.append((y, [(x, text)]))
    return [(y, sorted(cells)) for y, cells in lines]
