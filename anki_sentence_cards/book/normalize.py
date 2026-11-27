"""Clean raw book text. Order of operations matters (see comments)."""
import re

_QUOTES = {
    "“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
    "‘": "'", "’": "'", "‚": "'",
}
_DASHES = {"–": "-", "—": "-", "−": "-", "\u2010": "-"}
_HEADER_LINE = re.compile(r"^\s*(?:page\s+)?\d+\s*$", re.IGNORECASE)
_GAP = re.compile(r"\n[ \t]*(?:\n[ \t]*)+")
_MIN_GAPS = 10      # too few lines on the page to tell one shape from the other
_BLANK_SHARE = 0.9  # a real page keeps most of its lines next to each other


def _blank_gaps(lines):
    """How many blank lines sit between each pair of neighbouring text lines."""
    gaps, pending, seen = [], 0, False
    for line in lines:
        if line.strip():
            if seen:
                gaps.append(pending)
            seen, pending = True, 0
        elif seen:
            pending += 1
    return gaps


def _demote_single_blank_lines(text: str) -> str:
    """Undo the blank line layout extraction puts between every two lines.

    Layout mode marks vertical distance with blank lines, so a book set with
    wide leading comes back with one after every line. A single blank line
    then no longer means a new paragraph, and taking it for one would cut
    every sentence at the end of its line. Counting tells the two shapes
    apart; a wider gap still starts a paragraph.
    """
    gaps = _blank_gaps(text.split("\n"))
    if len(gaps) < _MIN_GAPS or sum(g == 1 for g in gaps) < _BLANK_SHARE * len(gaps):
        return text
    return _GAP.sub(lambda m: "\n\n" if m.group(0).count("\n") > 2 else "\n", text)


def normalize_query(query: str) -> str:
    """Same quote and dash folding the book text gets, for user-typed words."""
    for src, dst in {**_QUOTES, **_DASHES}.items():
        query = query.replace(src, dst)
    return query


def normalize(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    # 1. decide what a blank line means here, before anything reads one
    text = _demote_single_blank_lines(text)
    # 2. join words broken by a hyphen at end of line
    text = re.sub(r"(?<=[a-z])[-\u2010\u00ad]\n[ \t]*(?=[a-z])", "", text)
    text = text.replace("\u00ad", "")
    # a hyphen kept at line end must not gain a space after it
    text = re.sub(r"(?<=[A-Za-z][-\u2010])\n[ \t]*(?=\S)", "", text)
    # 3. drop running headers / page numbers and footnote markers
    text = "\n".join(ln for ln in text.split("\n") if not _HEADER_LINE.match(ln))
    text = re.sub(r"\[\d+\]", "", text)
    # 4. single newlines -> spaces, blank lines stay as paragraph boundaries
    text = text.replace("\xa0", " ")
    paragraphs = re.split(r"\n\s*\n", text)
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in paragraphs]
    text = "\n\n".join(p for p in paragraphs if p)
    # 5. quotes, dashes, spacing
    return normalize_query(text)
