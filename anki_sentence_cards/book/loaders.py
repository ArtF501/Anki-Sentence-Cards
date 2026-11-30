"""Load a book file (.txt, .epub, .pdf) into raw text."""
import posixpath
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET


# A zip hides a gigabyte of zeros in a few kilobytes, and an unpacked member
# goes straight into memory. A chapter of a novel is well under a megabyte.
MAX_MEMBER = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024


class UnsupportedFormat(Exception):
    pass


class BookLoadError(Exception):
    """The book file is unreadable or corrupt."""


def load_text(path: Path) -> str:
    path = Path(path)
    ext = path.suffix.lower()
    loader = {".txt": _load_txt, ".epub": _load_epub, ".pdf": _load_pdf}.get(ext)
    if loader is None:
        raise UnsupportedFormat("Unsupported book format: %r" % ext)
    try:
        return loader(path)
    except Exception as exc:
        raise BookLoadError("Cannot read %s: %s" % (path.name, exc)) from exc


def _load_txt(path: Path) -> str:
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


_BLOCK_TAGS = {"p", "div", "br", "li", "tr", "blockquote", "section",
               "h1", "h2", "h3", "h4", "h5", "h6"}
_SKIP_TAGS = {"script", "style", "head"}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _Budget:
    """Reads members of a zip while they stay within a sane size."""

    def __init__(self, z):
        self.z = z
        self.left = MAX_TOTAL

    def read(self, name: str) -> bytes:
        size = self.z.getinfo(name).file_size
        if size > MAX_MEMBER or size > self.left:
            raise ValueError("%s is too big to be part of a book" % name)
        self.left -= size
        return self.z.read(name)


def _load_epub(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        budget = _Budget(z)
        container = ET.fromstring(budget.read("META-INF/container.xml"))
        opf_path = next(e.get("full-path") for e in container.iter()
                        if _local(e.tag) == "rootfile")
        opf = ET.fromstring(budget.read(opf_path))
        manifest = {e.get("id"): e.get("href") for e in opf.iter()
                    if _local(e.tag) == "item"}
        spine = [e.get("idref") for e in opf.iter() if _local(e.tag) == "itemref"]
        base = posixpath.dirname(opf_path)
        chapters = []
        for idref in spine:
            href = manifest.get(idref)
            if not href:
                continue
            member = posixpath.normpath(posixpath.join(base, unquote(href.split("#")[0])))
            parser = _TextExtractor()
            parser.feed(budget.read(member).decode("utf-8", errors="replace"))
            chapters.append("".join(parser.parts))
    return "\n\n".join(chapters)


def _ensure_typing_extensions() -> None:
    """pypdf does an absolute `from typing_extensions import ...` on Python < 3.11.
    Expose the vendored copy under that name when the environment has none."""
    try:
        import typing_extensions as te
        usable = hasattr(te, "Self") and hasattr(te, "TypeAlias")
    except ImportError:
        usable = False
    if not usable:  # missing, or too old for pypdf (no Self before 4.0)
        from ..vendor import typing_extensions as vendored

        sys.modules["typing_extensions"] = vendored


def _ensure_pypdf():
    """Return a usable pypdf module.

    pypdf's own modules import each other absolutely (`from pypdf._utils
    import ...`), so importing the vendored copy as
    `anki_sentence_cards.vendor.pypdf` is not enough: those inner imports
    look for a top-level `pypdf` and fail with ModuleNotFoundError. Put the
    vendor directory on sys.path so the name resolves, appending rather
    than inserting so an environment that already ships pypdf keeps its own.
    """
    try:
        import pypdf  # Anki's own, or another add-on's

        return pypdf
    except ImportError:
        pass
    vendor = str(Path(__file__).resolve().parent.parent / "vendor")
    if vendor not in sys.path:
        sys.path.append(vendor)
    import pypdf

    return pypdf


SHORTFALL = 0.9  # below this share of the plain text, layout mode lost something


def _page_text(page) -> str:
    """One page as text, read in layout mode.

    The plain extractor decides where the spaces are by the size of the jump
    between two text runs, so a book that kerns or justifies its lines — which
    draws `speak` as `s` at one point and `peak` at the next — comes out as
    `s peak`, and the word is then neither readable nor findable. Layout mode
    measures where the glyphs actually land and does not invent that space.

    Its vertical spacing is turned off: it marks vertical distance with blank
    lines, and a blank line means a new paragraph downstream, so a book set
    with wide leading would come back with every line as its own paragraph —
    sentences cut at the line end and hyphenated words left broken.

    Layout mode is experimental: it can refuse a page, and it can quietly
    return less than the whole page (text inside a form object, or drawn with
    a rotated matrix, is dropped without an error). Either way the page is
    read the old way instead of coming back half empty.
    """
    try:
        text = page.extract_text(extraction_mode="layout",
                                 layout_mode_space_vertically=False) or ""
    except Exception:
        return page.extract_text() or ""
    plain = page.extract_text() or ""
    return plain if len(text) < SHORTFALL * len(plain) else text


def _load_pdf(path: Path) -> str:
    _ensure_typing_extensions()
    pypdf = _ensure_pypdf()

    reader = pypdf.PdfReader(str(path))
    return "\n".join(_page_text(page) for page in reader.pages)
