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


# ----------------------------------------------------------------------------- Document AI column splits
# Line boxes as Document AI returned them for circular 20/2007 (en), live run 9 Dec 2026: the margin column of clause
# numbers and the column of years in 3.2 came back as separate blocks.
def _ln(text, x0, y0, x1, y1, **kw):
    return {"text": text, "bbox": [x0, y0, x1, y1], **kw}


def test_margin_clause_numbers_go_back_on_their_paragraphs():
    from thula.compiler.ocr import join_split_rows

    lines = [_ln("iv", .087, .156, .099, .167), _ln("V", .083, .205, .096, .211), _ln("vi", .085, .293, .100, .303),
             _ln("Transfer Board should prepare a Scheme", .138, .138, .599, .153),
             _ln("Subject to the theorem of this National Teacher Transfer Policy every Teacher", .138, .153, .704, .169),
             _ln("Transfer Board should prepare a Scheme relevant to their functions and to act under such", .139, .167, .825, .184),
             _ln("Excess and subject wise balancing of teachers /transfers should be done by the Teacher", .137, .196, .826, .214),
             _ln("teacher should be provided with the opportunity to submit an appeal for this purpose.", .142, .272, .751, .290),
             _ln("In instances where a teacher who has obtained a transfers forwards an appeal", .142, .287, .694, .306)]
    out = [ln["text"] for ln in join_split_rows(lines)]
    assert out[1].startswith("iv Subject to the theorem")
    assert out[3].startswith("v Excess and subject")  # an upper-case V read by OCR is a roman numeral here
    assert out[5].startswith("vi In instances where")
    assert len(out) == 6 and not any(t in ("iv", "V", "vi") for t in out)


def test_a_column_of_values_goes_back_on_its_row_in_order():
    from thula.compiler.ocr import join_split_rows

    lines = [_ln("In a very difficult or difficult school", .20, .40, .50, .415),
             _ln("In a Non-congenial school", .20, .42, .40, .435),
             _ln("-03 years (Minimum)", .62, .401, .78, .414), _ln("-04 years (Minimum)", .62, .421, .78, .434)]
    assert [ln["text"] for ln in join_split_rows(lines)] == [
        "In a very difficult or difficult school -03 years (Minimum)", "In a Non-congenial school -04 years (Minimum)"]


def test_prose_columns_stray_marks_and_tables_are_left_alone():
    from thula.compiler.ocr import join_split_rows

    two_columns = [_ln("A long line of prose in the left column of a two column page.", .05, .1, .45, .115),
                   _ln("And another long line of prose in the right column beside it.", .55, .1, .95, .115)]
    assert join_split_rows(two_columns) == two_columns
    stray = [_ln("1.7 Opportunities should be provided by this Policy to lead the teachers' for their maximum", .142, .630, .823, .650),
             _ln("efficiency by the systematic management of the human resources in the field.", .170, .646, .733, .665),
             _ln("transparency", .169, .683, .264, .695), _ln("i", .832, .651, .839, .659)]
    assert [ln["text"] for ln in join_split_rows(stray)][:3] == [ln["text"] for ln in stray[:3]]
    table = [_ln("Reason", .1, .5, .2, .51, kind="table_row"), _ln("Periods", .6, .5, .7, .51, kind="table_row")]
    assert join_split_rows(table) == table


def test_ocr_marker_requires_half_overlap_and_a_non_table_neighbour():
    from thula.compiler.ocr import join_split_rows

    lines = [_ln("ii", .05, .10, .08, .12),
             _ln("Table cell", .10, .10, .80, .12, kind="table_row"),
             _ln("Next paragraph", .10, .115, .80, .135),
             {"text": "Line without geometry", "bbox": None}]
    assert join_split_rows(lines) == lines
