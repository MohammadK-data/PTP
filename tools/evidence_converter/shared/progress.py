"""Shows how a run is going: a live bar in the terminal, and every packet in OUT/convert.log."""
import logging
import shutil
import sys
import time


def clock(seconds):
    return f"{int(seconds) // 60}m{int(seconds) % 60:02d}s"


class Progress:
    def __init__(self, log_file, names, workers):
        self.waiting = dict.fromkeys(names)  # in the order they are worked on
        self.total, self.workers = len(names), workers
        self.count = self.failed = 0
        self.started = time.monotonic()
        self.log = logging.getLogger("evidence_converter")
        self.log.setLevel(logging.INFO)
        handler = logging.FileHandler(log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%Y-%m-%d %H:%M:%S"))
        self.log.addHandler(handler)

    def say(self, message):
        """A step of the run: on screen and in the log."""
        print(message, flush=True)
        self.log.info(message)

    def finished(self, name, result=None, error=None):
        """One packet is done. result is what convert() returned, error what it raised."""
        self.count += 1
        del self.waiting[name]
        place = f"{self.count}/{self.total}  {name}"
        if error is not None:
            self.failed += 1
            self.log.error(f"{place}  FAILED  {error!r}")
        else:
            ocr = f" ({result['ocr_pages']} by OCR)" if result["ocr_pages"] else ""
            self.log.info(f"{place}  {result['county']}  {result['pages']} pages{ocr}  {result['seconds']:.1f}s")
            for problem in result["checks"]:
                self.log.warning(f"{name}  to review: {problem}")
        self.show()

    def show(self):
        """Redraws the bar in a terminal; elsewhere prints a line every 100 packets."""
        live = sys.stdout.isatty()
        last = self.count == self.total
        if not live and self.count % 100 and not last:
            return
        elapsed = time.monotonic() - self.started
        filled, left = 10 * self.count // self.total, self.total - self.count
        line = (f"[{'#' * filled}{'-' * (10 - filled)}] {self.count}/{self.total} {100 * self.count // self.total}%"
                f"  {left} left" + (f"  ~{clock(elapsed / self.count * left)} to go" if left else f"  took {clock(elapsed)}")
                + (f"  {self.failed} failed" if self.failed else ""))
        if self.count % 100 == 0 or last:
            self.log.info(line)
        if left:
            line += "  now: " + ", ".join(list(self.waiting)[:self.workers])
        if live:
            line = line[:shutil.get_terminal_size().columns - 1]  # a wrapped line could not be redrawn
        print(f"\r{line}\033[K" if live else line, end="\n" if not live or last else "", flush=True)
