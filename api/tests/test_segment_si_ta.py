"""Clause segmentation of the Sinhala and Tamil circulars (Document AI output kept in data/circulars)."""

import pytest

from thula.compiler.ocr import fixture_path, load_fixture
from thula.compiler.segment import segment


@pytest.mark.parametrize("lang,minimum", [("en", 37), ("si", 30), ("ta", 25)])
def test_numbered_clauses_are_found_in_every_language(lang, minimum):
    clauses = [c["clause"] for c in segment(load_fixture(fixture_path("20/2007", lang)))]
    assert len(clauses) >= minimum, clauses
    for must in ("1.1", "1.8", "2.4", "3.2", "3.4", "4.1"):
        assert must in clauses, (lang, must)


def test_sinhala_clause_text_is_unicode_sinhala():
    ocr = load_fixture(fixture_path("20/2007", "si"))
    c = next(c for c in segment(ocr) if c["clause"] == "3.2")
    assert sum("඀" <= ch <= "෿" for ch in c["text"]) > 50
