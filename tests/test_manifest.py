"""The manifest is what makes the folder installable as a file.

Anki validates it against a schema that requires `package` and `name`, and
refuses the whole .ankiaddon when a key is missing. `package` also fixes the
folder the add-on lands in: a different one would look like a fresh add-on
and lose the user's settings (they live in that folder's meta.json).
"""
import json
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "anki_sentence_cards"


def test_manifest_has_the_keys_anki_requires():
    data = json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))
    assert data["package"] == PKG.name
    assert data["name"]
    assert isinstance(data.get("min_point_version"), int)
