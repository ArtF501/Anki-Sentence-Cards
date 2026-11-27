from pathlib import Path

from anki_sentence_cards.book.normalize import normalize


def test_hyphen_linebreak_is_joined():
    assert "contemporary" in normalize("contem-\nporary man")


def test_real_hyphen_before_newline_with_capital_is_kept():
    assert "Anglo-" in normalize("the Anglo-\nSaxon king")


def test_paragraph_internal_newlines_become_spaces():
    assert normalize("one\ntwo\nthree\n\nfour") == "one two three\n\nfour"


def test_curly_quotes_and_dashes_normalized():
    out = normalize("“I can’t,” he said — ‘no’.")
    assert out == "\"I can't,\" he said - 'no'."


def test_page_headers_and_footnote_markers_removed():
    out = normalize("Page 42\n\nHello there.[3] Next\nline.\n\n17\n\nEnd.")
    assert "Page 42" not in out and "[3]" not in out and "17" not in out
    assert out == "Hello there. Next line.\n\nEnd."


def test_broken_lines_fixture():
    raw = (Path(__file__).parent / "fixtures" / "broken_lines.txt").read_text(encoding="utf-8")
    out = normalize(raw)
    assert "contemporary" in out
    assert "Page" not in out and "[3]" not in out
    assert "\"I can't wait,\" he said, \"for the next train.\"" in out


def test_unicode_hyphen_and_soft_hyphen_are_joined():
    assert "contemporary" in normalize("contem‐\nporary man")
    assert "contemporary" in normalize("contem­\nporary man")


def test_kept_hyphen_gets_no_space():
    assert normalize("the Anglo-\nSaxon king") == "the Anglo-Saxon king"


def test_normalize_query_folds_quotes_and_dashes():
    from anki_sentence_cards.book.normalize import normalize_query
    assert normalize_query("don’t well–known") == "don't well-known"


def test_hyphen_join_survives_indented_continuation():
    assert normalize("inter-\n   esting") == "interesting"
    assert normalize("Anglo-\n   Saxon") == "Anglo-Saxon"
    assert normalize("end-\n\nNext") == "end-\n\nNext"


def test_u2010_hyphen_is_folded():
    assert normalize("well‐known") == "well-known"


def _spaced(lines, gap=1):
    """Lines separated by `gap` blank lines, as layout extraction returns a
    page whose leading is wide enough to look like a paragraph break."""
    return ("\n" * (gap + 1)).join(lines)


LINES = ["The lamp was lit and the room felt warm", "and quiet, so he sat down",
         "with the letter that had arrived", "that morning and read it twice",
         "before he put it away again", "without a word to anybody.",
         "She watched him from the door", "and said nothing at all,",
         "because there was nothing left", "that either of them could say",
         "about the letter or about", "the morning it had come."]


def test_blank_line_between_every_line_is_not_a_paragraph_break():
    out = normalize(_spaced(LINES))
    assert out.startswith("The lamp was lit and the room felt warm and quiet, "
                          "so he sat down with the letter")
    assert "\n\n" not in out


def test_wider_gap_still_starts_a_paragraph_in_such_a_page():
    text = _spaced(LINES[:6]) + "\n\n\n" + _spaced(LINES[6:])
    out = normalize(text)
    assert out.count("\n\n") == 1
    assert out.split("\n\n")[1].startswith("She watched him from the door")


def test_ordinary_page_keeps_its_paragraph_breaks():
    text = "\n".join(LINES[:6]) + "\n\n" + "\n".join(LINES[6:])
    out = normalize(text)
    assert out.count("\n\n") == 1
    assert out.split("\n\n")[1].startswith("She watched him from the door")
