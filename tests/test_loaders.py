import sys
import zipfile
from pathlib import Path

import pytest

from anki_sentence_cards.book import loaders
from anki_sentence_cards.book.loaders import BookLoadError, UnsupportedFormat, load_text
from anki_sentence_cards.vendor import typing_extensions as vendored_te
from anki_sentence_cards.book.normalize import normalize
from anki_sentence_cards.book.sentences import split_sentences

FIX = Path(__file__).parent / "fixtures"
OPENING = "The light of the old lamp fell across the table where Mr. Angier sat waiting."


@pytest.mark.parametrize("name", ["sample.txt", "sample.epub", "sample.pdf"])
def test_all_formats_give_same_opening_sentence(name):
    sentences = split_sentences(normalize(load_text(FIX / name)))
    assert sentences[0] == OPENING


def test_formats_agree_on_sentence_count():
    counts = {
        n: len(split_sentences(normalize(load_text(FIX / n))))
        for n in ("sample.txt", "sample.epub", "sample.pdf")
    }
    assert len(set(counts.values())) == 1, counts


def test_unsupported_extension_raises(tmp_path):
    p = tmp_path / "book.docx"
    p.write_bytes(b"x")
    with pytest.raises(UnsupportedFormat):
        load_text(p)
    assert issubclass(UnsupportedFormat, Exception) and loaders.UnsupportedFormat is UnsupportedFormat


def test_txt_non_utf8_encoding_is_decoded(tmp_path):
    p = tmp_path / "b.txt"
    p.write_bytes("café “ok”".encode("cp1252"))
    assert load_text(p) == "café “ok”"


def test_pdf_loads_without_system_typing_extensions(monkeypatch):
    # None in sys.modules makes `import typing_extensions` raise ImportError,
    # as on a Python 3.9 Anki without the package.
    monkeypatch.setitem(sys.modules, "typing_extensions", None)
    text = load_text(FIX / "sample.pdf")
    assert text.startswith("The light of the old lamp")
    assert sys.modules["typing_extensions"] is vendored_te


@pytest.mark.parametrize("name,data", [
    ("bad.epub", b"not a zip"),
    ("bad.pdf", b"not a pdf"),
])
def test_corrupt_files_raise_book_load_error(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    with pytest.raises(BookLoadError):
        load_text(p)


def test_epub_without_rootfile_raises_book_load_error(tmp_path):
    p = tmp_path / "x.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("META-INF/container.xml", "<container><rootfiles/></container>")
    with pytest.raises(BookLoadError):
        load_text(p)


def test_epub_broken_manifest_raises_book_load_error(tmp_path):
    p = tmp_path / "x.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="c.opf"/></rootfiles></container>')
        z.writestr("c.opf", '<package><manifest><item id="a" href="missing.xhtml"/></manifest><spine><itemref idref="a"/></spine></package>')
    with pytest.raises(BookLoadError):
        load_text(p)


def test_missing_txt_raises_book_load_error(tmp_path):
    with pytest.raises(BookLoadError):
        load_text(tmp_path / "nope.txt")


def test_txt_utf16_with_bom(tmp_path):
    p = tmp_path / "u.txt"
    p.write_bytes("Hello “world”".encode("utf-16"))
    assert load_text(p) == "Hello “world”"


def test_old_typing_extensions_is_replaced(monkeypatch):
    import types
    old = types.ModuleType("typing_extensions")  # no Self / TypeAlias
    monkeypatch.setitem(sys.modules, "typing_extensions", old)
    loaders._ensure_typing_extensions()
    assert sys.modules["typing_extensions"] is vendored_te


def test_good_typing_extensions_is_kept(monkeypatch):
    import types
    good = types.ModuleType("typing_extensions")
    good.Self = good.TypeAlias = object()
    monkeypatch.setitem(sys.modules, "typing_extensions", good)
    loaders._ensure_typing_extensions()
    assert sys.modules["typing_extensions"] is good


def _tiny_pdf(lines):
    stream = "BT /F1 12 Tf 14 TL 50 700 Td " + " T* ".join("(%s) Tj" % l for l in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        "<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode()
    x = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    out += "".join("%010d 00000 n \n" % o for o in offs).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)).encode()
    return out


def test_pdf_hyphenated_line_break_is_joined(tmp_path):
    p = tmp_path / "h.pdf"
    p.write_bytes(_tiny_pdf(["It was an inter-", "esting book about Anglo-", "Saxon kings."]))
    text = normalize(load_text(p))
    assert "interesting book" in text
    assert "Anglo-Saxon kings" in text


def _positioned_pdf(pages):
    """PDF whose text runs are each placed with their own Tm.

    This is how a typeset book draws a line it has kerned or justified, and
    it is what makes the plain extractor guess a space in the middle of a
    word. `pages` is [[(x, y, text), ...], ...], one list of runs per page.
    """
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    kids, streams = [], []
    for i, runs in enumerate(pages):
        num = 3 + i * 2
        kids.append("%d 0 R" % num)
        body = " ".join("1 0 0 1 %d %d Tm (%s) Tj" % (x, y, t) for x, y, t in runs)
        streams.append((num, "BT /F1 12 Tf " + body + " ET"))
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(kids), len(pages))
    font = 3 + len(pages) * 2
    for num, stream in streams:
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    "/Contents %d 0 R /Resources << /Font << /F1 %d 0 R >> >> >>"
                    % (num + 1, font))
        objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode()
    x = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    out += "".join("%010d 00000 n \n" % o for o in offs).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, x)).encode()
    return out


def test_pdf_word_split_across_text_runs_stays_whole(tmp_path):
    p = tmp_path / "split.pdf"
    p.write_bytes(_positioned_pdf([[(50, 700, "He wanted to s"),
                                    (125, 700, "peak to her.")]]))
    assert "speak to her" in load_text(p)


def test_pdf_falls_back_to_plain_when_layout_fails(tmp_path, monkeypatch):
    p = tmp_path / "ok.pdf"
    p.write_bytes(_positioned_pdf([[(50, 700, "A plain sentence.")]]))
    pypdf = loaders._ensure_pypdf()
    original = pypdf._page.PageObject.extract_text

    def picky(self, *a, **kw):
        if kw.get("extraction_mode") == "layout":
            raise ValueError("layout mode gave up")
        return original(self, *a, **kw)

    monkeypatch.setattr(pypdf._page.PageObject, "extract_text", picky)
    assert "A plain sentence." in load_text(p)


# a page of a book set with wide leading: 26pt of leading on a 12pt body, the
# shape that makes layout extraction mark every line as its own paragraph
_WIDE_LEADING = 26
_PAGE_ONE = ["The lamp was lit and the room felt warm and",
             "quiet, so he sat down to read the letter",
             "that had come in the morning. It was an",
             "unremark-",
             "able sort of letter, written in a hurry.",
             "He put it down and looked at the window",
             "for a while without seeing anything at all.",
             "Then he read it again, more slowly, and",
             "found nothing in it that he had missed.",
             "She wrote that she would come back to the"]
_PAGE_TWO = ["house before the end of the summer, and",
             "that he was not to tell anybody at all.",
             "He folded the letter and put it away.",
             "The room had gone cold while he sat there."]


def _wide_pages():
    pages = []
    for n, lines in enumerate((_PAGE_ONE, _PAGE_TWO), 1):
        runs = [(50, 700 - i * _WIDE_LEADING, t) for i, t in enumerate(lines)]
        runs.append((300, 60, str(n)))  # page number at the foot
        pages.append(runs)
    return pages


def test_wide_leading_book_keeps_whole_sentences(tmp_path):
    p = tmp_path / "wide.pdf"
    p.write_bytes(_positioned_pdf(_wide_pages()))
    sentences = split_sentences(normalize(load_text(p)))
    assert "unremarkable sort of letter" in " ".join(sentences)
    assert ("She wrote that she would come back to the house before the end "
            "of the summer, and that he was not to tell anybody at all."
            in sentences)
    assert len(sentences) == 7, sentences


def _rotated_pdf():
    """A page whose only text is drawn with a rotated matrix. Layout mode
    drops rotated text without raising, so this is the quiet way a page can
    come back empty."""
    stream = ("BT /F1 12 Tf 0 1 -1 0 300 400 Tm "
              "(A page whose only text is rotated.) Tj ET")
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        "<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode()
    x = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    out += "".join("%010d 00000 n \n" % o for o in offs).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, x)).encode()
    return out


def test_page_layout_mode_drops_is_read_the_old_way(tmp_path):
    p = tmp_path / "rotated.pdf"
    p.write_bytes(_rotated_pdf())
    assert "A page whose only text is rotated." in load_text(p)


def test_epub_with_an_oversized_member_is_refused(tmp_path, monkeypatch):
    """A zip can hide a gigabyte of zeros in a few kilobytes. The book is the
    user's own file, but the add-on is given to other people too, and an
    unpacked member goes straight into memory."""
    monkeypatch.setattr(loaders, "MAX_MEMBER", 1024)
    p = tmp_path / "bomb.epub"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml",
                   '<container><rootfile full-path="c.opf"/></container>')
        z.writestr("c.opf", '<package><manifest><item id="a" href="a.xhtml"/>'
                            '</manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml", "<p>" + "A" * 50000 + "</p>")
    with pytest.raises(BookLoadError):
        load_text(p)
