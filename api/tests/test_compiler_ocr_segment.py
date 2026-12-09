"""OCR normalisation, legacy-font detection, Document AI conversion, and clause segmentation on the real circular."""

from pathlib import Path

import pytest
from google.cloud import documentai_v1 as documentai

from thula.compiler.ocr import (character_error_rate, detect_legacy_font, document_to_pages, load_fixture,
                                normalise, normalise_for_match, ocr_circular)
from thula.compiler.segment import segment
from thula.config import REPO

FIXTURE = REPO / "data/circulars/NTTP-20-2007-en.pages.json"


@pytest.fixture(scope="module")
def clauses():
    ocr = load_fixture(FIXTURE)
    ocr.update(language="en", circular_no="20/2007", document="NTTP")
    return {c["clause"]: c for c in segment(ocr)}


def test_normalise_keeps_zwj_and_nfc():
    assert normalise("a​  b\n c") == "a b c"
    assert "‍" in normalise("ක්‍ර")  # Sinhala conjunct joiner kept
    assert normalise("é") == "é"
    assert normalise_for_match("‘Quote’ – X") == "'quote' - x"


def test_legacy_font_detector():
    assert detect_legacy_font("ශ්‍රී ලංකා ගුරු ස්ථාන මාරු", "si")["legacy"] is False
    assert detect_legacy_font("YS% ,xld .=re ia:dk udre ¨Ã¾Á ÚÝã", "si")["legacy"] is True
    assert detect_legacy_font("anything", "en")["legacy"] is False


def test_fixture_mode_ocr():
    out = ocr_circular(REPO / "data/raw/circulars/NTTP-20-2007-en.pdf", language="en", circular_no="20/2007",
                       document="NTTP", engine="fixture")
    assert len(out["pages"]) == 6 and out["engine"] == "fixture"
    si = ocr_circular(Path("x.pdf"), language="si", circular_no="20/2007", document="NTTP", engine="fixture")
    assert len(si["pages"]) == 5 and not si["legacy_font"]["legacy"]  # Document AI output kept in the repo
    with pytest.raises(FileNotFoundError):
        ocr_circular(Path("x.pdf"), language="si", circular_no="99/2030", document="NTTP", engine="fixture")


def test_document_ai_conversion_uses_layout_and_tables():
    text = "3.2 Period of Service\nReason | Periods\n"
    nv = lambda x0, y0, x1, y1: documentai.BoundingPoly(normalized_vertices=[  # noqa: E731
        documentai.NormalizedVertex(x=x0, y=y0), documentai.NormalizedVertex(x=x1, y=y0),
        documentai.NormalizedVertex(x=x1, y=y1), documentai.NormalizedVertex(x=x0, y=y1)])
    seg = lambda a, b: documentai.Document.TextAnchor(text_segments=[  # noqa: E731
        documentai.Document.TextAnchor.TextSegment(start_index=a, end_index=b)])
    Page = documentai.Document.Page
    doc = documentai.Document(text=text, pages=[Page(
        page_number=4, dimension=Page.Dimension(width=1000, height=1400),
        lines=[Page.Line(layout=Page.Layout(text_anchor=seg(0, 22), bounding_poly=nv(.1, .1, .5, .12), confidence=.98)),
               Page.Line(layout=Page.Layout(text_anchor=seg(22, 39), bounding_poly=nv(.1, .5, .8, .52)))],
        tables=[Page.Table(layout=Page.Layout(bounding_poly=nv(.05, .45, .9, .7)))])])
    out = document_to_pages(doc)
    pg = out["pages"][0]
    assert pg["page"] == 4 and pg["width"] == 1000
    assert pg["lines"][0] == {"text": "3.2 Period of Service", "bbox": [.1, .1, .5, .12], "confidence": .98}
    assert pg["lines"][1]["kind"] == "table_row"


def test_cer():
    assert character_error_rate("abcd", "abcd") == 0
    assert character_error_rate("abxd", "abcd") == 0.25


def test_segmentation_finds_real_clauses(clauses):
    expected = ["preamble", "1", *[f"1.{i}" for i in range(1, 9)], "2", "2.1", "2.2", "2.3", "2.4",
                "2.4 (i)", "2.4 (ii)", "2.4 (iii)", "2.4 (iv)", "2.5", "3", "3.1", "3.2", "3.3", "3.4",
                *[f"3.4 ({r})" for r in ["i", "ii", "iii", "iv", "v", "vi", "vii"]], "4", "4.1", "5", "6", "7"]
    assert list(clauses) == expected


def test_segmentation_traps(clauses):
    assert "3.5. (a)" in clauses["2.3"]["text"]             # cross-reference is not a clause
    assert "3.Provincial Director" in clauses["2.2"]["text"]  # numbered member list is not clause 3
    assert "5.Issue Transfer letters" in clauses["4.1"]["text"]  # table row is not clause 5
    assert "i More popular schools" in clauses["3.1"]["text"]  # short roman list folded into 3.1
    assert "5 categories" in clauses["3.1"]["text"]
    assert "1. Spouse" in clauses["3.4 (ii)"]["text"]
    assert "Auditor General" not in clauses["7"]["text"]      # distribution list dropped
    assert clauses["3.4 (iii)"]["page"] == 5 and clauses["3.4 (ii)"]["page"] == 4
