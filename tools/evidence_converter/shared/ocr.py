"""OCR for pages with no usable text, using Apple Vision through ocr_pages.swift."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCALES = (4, 3, 5, 2.5, 3.5)  # render sizes, tried in this order
# Cyrillic letters the reader sometimes returns for the Latin ones they look like
LOOKALIKES = str.maketrans("\u0410\u0412\u0421\u0415\u041d\u041a\u041c\u041e\u0420\u0422\u0425\u0417\u0430\u0441\u0435\u043e\u0440\u0445",
                           "ABCEHKMOPTX3aceopx")


def build(out):
    """Compile the reader into OUT. None where it cannot run (macOS only)."""
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        print("warning: swiftc not found, pages without a text layer will be skipped", file=sys.stderr)
        return None
    binary, source = out / ".ocr_pages", Path(__file__).with_name("ocr_pages.swift")
    if not binary.exists() or binary.stat().st_mtime < source.stat().st_mtime:
        subprocess.run(["swiftc", "-O", str(source), "-o", str(binary)], check=True)
    return str(binary.resolve())


def read_pages(binary, pdf, page_numbers, scale=SCALES[0]):
    """{page: [(x, y from the top, word)]}, x and y as fractions of the page."""
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(pdf)
        tmp.flush()
        out = subprocess.run([binary, tmp.name, str(scale), *map(str, page_numbers)],
                             capture_output=True, check=True, timeout=600)
    return {int(page): [(x, y, word.translate(LOOKALIKES)) for x, y, word in words]
            for page, words in json.loads(out.stdout).items()}
