"""Offline regression tests for OCR reading order, clause provenance, and structured rule drafts."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from google.cloud import documentai_v1 as documentai

from thula.compiler import compile as compiler
from thula.compiler.ocr import document_to_pages, fixture_path, join_split_rows, load_fixture
from thula.compiler.segment import segment


def _line(text, bbox=None, **fields):
    return {"text": text, "bbox": bbox, **fields}


def test_load_fixture_normalises_every_page_and_preserves_layout():
    """Fixture text is normalised without dropping layout, table annotations, or document metadata."""
    box = [0.1, 0.2, 0.8, 0.3]
    raw = {"language": "si", "pages": [
        {"page": 1, "lines": [_line("  Cafe\u0301\n  policy ", box, kind="table_row")]},
        {"page": 2, "lines": [_line("ක්\u200dර\u200b   පද")]},
    ]}
    path = Mock(spec=Path)
    path.read_text.return_value = json.dumps(raw, ensure_ascii=False)
    assert load_fixture(path) == {"language": "si", "pages": [
        {"page": 1, "lines": [_line("Café policy", box, kind="table_row")]},
        {"page": 2, "lines": [_line("ක්\u200dර පද")]},
    ]}


def _document_line(spans, vertices=()):
    return {"layout": {
        "text_anchor": {"text_segments": [{"start_index": start, "end_index": end} for start, end in spans]},
        "bounding_poly": {"vertices": [{"x": x, "y": y} for x, y in vertices]},
    }}


def test_document_to_pages_combines_anchor_spans_and_skips_blank_lines():
    """Discontinuous anchors concatenate in order and whitespace-only spans produce no line."""
    doc = documentai.Document(text="Board OMIT rules  ", pages=[{
        "page_number": 2, "dimension": {"width": 800, "height": 400},
        "lines": [_document_line([(0, 6), (11, 16)], [(600, 100), (80, 40)]),
                  _document_line([(16, 18)])],
    }])
    page, = document_to_pages(doc)["pages"]
    assert page["lines"] == [_line("Board rules", [0.1, 0.1, 0.75, 0.25], confidence=0.0)]


def test_document_to_pages_keeps_text_when_pixel_geometry_has_no_scale():
    """Pixel vertices without page dimensions leave citation text available for page-level display."""
    doc = documentai.Document(text="Board", pages=[{
        "page_number": 3, "lines": [_document_line([(0, 5)], [(9, 12), (20, 30)])],
    }])
    page, = document_to_pages(doc)["pages"]
    assert page == {"page": 3, "width": None, "height": None, "lines": [_line("Board", confidence=0.0)]}


def test_document_to_pages_joins_at_later_position_even_when_margin_is_read_last():
    """OCR conversion restores left-to-right text at the later index and unions both pixel boxes."""
    doc = documentai.Document(text="Review formsHeading(IV)", pages=[{
        "page_number": 1, "dimension": {"width": 100, "height": 100},
        "lines": [_document_line([(0, 12)], [(20, 50), (90, 60)]),
                  _document_line([(12, 19)], [(10, 20), (80, 30)]),
                  _document_line([(19, 23)], [(5, 51), (12, 62)])],
    }])
    page, = document_to_pages(doc)["pages"]
    assert [(ln["text"], ln["bbox"]) for ln in page["lines"]] == [
        ("Heading", [0.1, 0.2, 0.8, 0.3]), ("(iv) Review forms", [0.05, 0.5, 0.9, 0.62]),
    ]


@pytest.mark.parametrize("marker", ["(IV)", "7.", "3.4"])
def test_bare_marker_cannot_be_the_right_half_of_an_aligned_row(marker):
    """Even with complete vertical overlap a right-margin clause label cannot finish the text to its left."""
    lines = [_line("Applications close in May", [0.1, 0.2, 0.7, 0.3]),
             _line(marker, [0.8, 0.2, 0.9, 0.3])]
    assert join_split_rows(lines) == lines


@pytest.mark.parametrize("top,joins", [(0.1875, True), (0.188, False)], ids=["half", "below-half"])
def test_join_threshold_uses_half_the_shorter_height(top, joins):
    """Exactly half of the short line is enough even when most of the taller line is outside it."""
    left = _line("5.", [0.1, 0.125, 0.2, 0.25])
    right = _line("Board timetable", [0.3, top, 0.8, 0.5])
    expected = [_line("5. Board timetable", [0.1, 0.125, 0.8, 0.5])] if joins else [left, right]
    assert join_split_rows([left, right]) == expected


def test_marker_joins_only_nearest_eligible_line():
    """Two qualifying body lines compete for one margin marker and the closer centre wins."""
    marker = _line("2.1", [0.1, 0.25, 0.2, 0.35])
    farther = _line("Previous paragraph", [0.3, 0.21, 0.8, 0.31])
    nearer = _line("Board membership", [0.3, 0.25, 0.8, 0.35])
    assert join_split_rows([marker, farther, nearer]) == [
        farther, _line("2.1 Board membership", [0.1, 0.25, 0.8, 0.35]),
    ]


def test_table_marker_cannot_absorb_an_adjacent_prose_line():
    """A left-hand cell is excluded even when its right-hand neighbour is ordinary prose."""
    lines = [_line("3.", [0.1, 0.4, 0.2, 0.5], kind="table_row"),
             _line("Annual review", [0.3, 0.4, 0.8, 0.5])]
    assert join_split_rows(lines) == lines


def test_english_clause_references_partition_the_transcription():
    """All 37 clauses reconstruct their text from consecutive source lines through the distribution cutoff."""
    ocr = load_fixture(fixture_path("20/2007", "en"))
    lines = {(p["page"], i): ln["text"] for p in ocr["pages"] for i, ln in enumerate(p["lines"])}
    refs = list(lines)
    cutoff = next(i for i, ref in enumerate(refs) if lines[ref].lower().startswith("copies"))
    clauses = segment(ocr)
    assert len(clauses) == 37
    covered = []
    for clause in clauses:
        cited = [tuple(ref) for ref in clause["line_refs"]]
        assert clause["text"] == " ".join(lines[ref] for ref in cited)
        assert clause["pages"] == sorted({page for page, _ in cited})
        covered.extend(cited)
    assert covered == refs[:cutoff]


@pytest.mark.parametrize("lang,clause_id,heading", [
    ("si", "2", "2. ගුරුමාරු මණ්ඩල"),
    ("ta", "4", "04. இடமாற்றம் மேற்கொள்ளும் கால எல்லை"),
])
def test_local_script_top_level_heading_starts_its_own_clause(lang, clause_id, heading):
    """Sinhala and Tamil letters start top-level clauses and leading zeroes disappear from the ID."""
    clauses = segment(load_fixture(fixture_path("20/2007", lang)))
    clause, = [c for c in clauses if c["clause"] == clause_id]
    assert clause["title"] == heading
    assert clause["language"] == lang


def test_tamil_digit_after_roman_marker_keeps_age_rule_in_its_own_clause():
    """Rejoining the Tamil OCR columns puts the age limit and continuation in 3.4 (i) on page four."""
    ocr = load_fixture(fixture_path("20/2007", "ta"))
    for page in ocr["pages"]:
        page["lines"] = join_split_rows(page["lines"])
    clauses = {c["clause"]: c for c in segment(ocr)}
    age = clauses["3.4 (i)"]
    assert age["text"].startswith("(i) 55 வயதை")
    assert age["text"].endswith("இடமாற்றங்களை மேற்கொள்ளக்கூடாது.")
    assert age["pages"] == [4]
    assert clauses["3.4 (ii)"]["title"].startswith("(ii) சுகாதார")


def test_out_of_sequence_roman_marker_remains_with_the_preceding_item():
    """A skipped roman numeral stays in the current clause and does not consume the next expected numeral."""
    first = "(i) The committee reviews every application before the annual meeting is convened."
    skipped = "(iii) An annotation from a separate list."
    second = "(ii) The committee records its reasons and sends the decision to the applicant."
    ocr = {"pages": [{"page": 1, "lines": [_line(t) for t in ("1.1 Review", first, skipped, second)]}]}
    clauses = segment(ocr)
    assert [(c["clause"], c["text"]) for c in clauses] == [
        ("1.1", "1.1 Review"), ("1.1 (i)", first + " " + skipped), ("1.1 (ii)", second),
    ]


def test_quote_folds_typography_unicode_and_line_breaks_before_matching():
    """A verbatim excerpt with OCR typography and combining accents earns an exact substring score."""
    text = "Scope. The “Café” — review\nperiod opens in May."
    assert compiler.verify_quote('"CAFE\u0301" - REVIEW  period', text) == (True, 1.0)


@pytest.mark.parametrize("errors,verified,score", [(2, True, 0.98), (3, True, 0.97), (4, False, 0.96)])
def test_ocr_substitutions_straddle_the_inclusive_quote_threshold(errors, verified, score):
    """Two, three, and four interior substitutions in a 100-character excerpt bracket the 97% threshold."""
    excerpt = "The committee must review each application and record its reasons before issuing a transfer decision"
    assert len(excerpt) == 100
    positions = (20, 40, 60, 80)[:errors]
    quote = "".join("~" if i in positions else ch for i, ch in enumerate(excerpt))
    assert compiler.verify_quote(quote, "Review policy. " + excerpt + ". Appeals may follow.") == (verified, score)


def test_invisible_only_quote_is_unverified():
    """An empty quote after normalisation cannot earn a substring match."""
    assert compiler.verify_quote("\u200b \n ", "Ordinary clause text") == (False, 0.0)


NOTICE = "The board must publish its decision"
DEADLINE = "within ten working days."
QUOTE = NOTICE + " " + DEADLINE
OTHER = "Separate consent must be obtained before publication."


@pytest.fixture
def draft(monkeypatch):
    """Compile a supplied structured model response against a small circular with two numbered clauses."""
    ocr = {
        "document": "Practice circular", "circular_no": "17/2099", "language": "en",
        "pages": [
            {"page": 1, "lines": [_line("Preamble"), _line("1.1 Publication", [0.1, 0.8, 0.9, 0.9])]},
            {"page": 2, "lines": [_line(NOTICE, [0.2, 0.1, 0.8, 0.15]), _line(DEADLINE, [0.1, 0.2, 0.7, 0.25]),
                                  _line("1.2 Consent"), _line(OTHER)]},
        ],
    }
    ai = Mock(live=False)
    monkeypatch.setattr(compiler, "get_ai", lambda: ai)

    def run(*rules):
        ai.generate_json.return_value = {"rules": list(rules)}
        return compiler.compile_clauses(segment(ocr), ocr, prefix="P17")

    return run


def _candidate(rule_id="P17-publication", clause="1.1", quote=QUOTE, **fields):
    return {"rule_id": rule_id, "kind": "procedural", "title": "Publish decisions",
            "params": {"summary": "Publish board decisions"}, "strength": "informational",
            "applies_to": {"service": "Teachers", "school_scope": "any"}, "status": "draft",
            "source": {"clause": clause, "quote": quote}, **fields}


def test_draft_uses_quoted_page_and_union_of_quoted_lines(draft):
    """Authoritative citation metadata replaces model guesses and only the matching lines are highlighted."""
    candidate = _candidate()
    candidate["source"].update(page=8, bbox=[0, 0, 1, 1], document="Misread title", language="si")
    result = draft(candidate)
    rule, = result["rules"]
    assert result["rejected"] == []
    assert rule["source"] == {
        "document": "Practice circular", "circular_no": "17/2099", "language": "en",
        "clause": "1.1", "quote": QUOTE, "page": 2, "bbox": [0.1, 0.1, 0.8, 0.25], "quote_verified": True,
    }


def test_page_only_ocr_produces_a_verified_page_citation(draft):
    """A verified quote on a page without layout carries its page number and omits the highlight."""
    result = draft(_candidate(clause="1.2", quote=OTHER))
    rule, = result["rules"]
    assert rule["source"]["quote_verified"] is True
    assert rule["source"]["page"] == 2 and "bbox" not in rule["source"]


def test_quote_from_different_known_clause_cannot_receive_model_approval(draft):
    """Text found elsewhere in the circular still needs interpretation and retains the reviewer's context."""
    candidate = _candidate(quote=OTHER, status="approved", approved_by="demo-officer",
                           approved_at="2099-01-01T00:00:00Z", interpretation_note="Review scope.")
    candidate["source"]["quote_verified"] = True
    rule, = draft(candidate)["rules"]
    assert rule["status"] == "needs_interpretation"
    assert rule["source"]["quote_verified"] is False
    assert "approved_by" not in rule and "approved_at" not in rule
    assert "Review scope." in rule["interpretation_note"] and "1.1" in rule["interpretation_note"]


def test_verified_draft_cannot_inherit_human_review_or_version_history(draft):
    """A model cannot set approval, officer tests, or a previous version even with a verified citation."""
    rule, = draft(_candidate(status="approved", approved_by="demo-officer", approved_at="2099-01-01T00:00:00Z",
                             version=7, supersedes="old-rule", tests=[]))["rules"]
    assert rule["status"] == "draft" and rule["source"]["quote_verified"] is True
    assert rule["version"] == 1
    assert {"approved_by", "approved_at", "tests", "supersedes"}.isdisjoint(rule)


def test_valid_quote_preserves_model_uncertainty(draft):
    """A model-flagged rule with a verified quote stays flagged and receives an explanation."""
    rule, = draft(_candidate(status="needs_interpretation"))["rules"]
    assert rule["status"] == "needs_interpretation" and rule["source"]["quote_verified"] is True
    assert rule["interpretation_note"].strip()


def test_rule_ids_sanitised_and_disambiguated_in_response_order(draft):
    """Unsafe punctuation is removed and colliding slugs keep distinct stable IDs."""
    result = draft(_candidate("..board / notice.."), _candidate("board-notice"), _candidate("board notice"))
    assert result["rejected"] == []
    assert [r["rule_id"] for r in result["rules"]] == ["board-notice", "board-notice-2", "board-notice-3"]


def test_missing_or_unusable_rule_id_falls_back_to_prefix_and_clause(draft):
    """Both absent and unusable IDs receive a clause-based fallback before collision handling."""
    missing = _candidate()
    del missing["rule_id"]
    result = draft(missing, _candidate("?!"))
    assert [r["rule_id"] for r in result["rules"]] == ["P17-1.1-rule", "P17-1.1-rule-2"]


def test_long_rule_id_fits_schema_limit(draft):
    """An overlong model slug is truncated to the 80-character schema limit."""
    slug = "P17-" + "a" * 90
    rule, = draft(_candidate(slug))["rules"]
    assert rule["rule_id"] == slug[:80]


@pytest.mark.xfail(strict=True, reason="BUG: A collision suffix pushes an 80-character rule ID beyond the schema limit.")
def test_colliding_max_length_ids_keep_both_valid_rules(draft):
    """Two distinct obligations with the same maximum-length slug should both receive valid unique IDs."""
    slug = "a" * 80
    result = draft(_candidate(slug), _candidate(slug, "1.2", OTHER, title="Obtain consent",
                                               params={"summary": "Obtain consent before publication"}))
    assert result["rejected"] == []
    ids = [r["rule_id"] for r in result["rules"]]
    assert len(set(ids)) == 2 and all(len(rid) <= 80 for rid in ids)


@pytest.mark.parametrize("missing", ["source", "clause", "quote", "applies_to", "params"])
def test_missing_fields_reject_only_the_affected_candidate(draft, missing):
    """A missing citation or required rule field produces a reviewable rejection and leaves its sibling usable."""
    bad = _candidate("incomplete")
    container = bad["source"] if missing in {"clause", "quote"} else bad
    del container[missing]
    result = draft(bad, _candidate())
    assert result["candidates"] == 2
    assert [r["rule_id"] for r in result["rules"]] == ["P17-publication"]
    rejected, = result["rejected"]
    assert rejected["candidate"] == bad
    reason = "unknown clause" if missing in {"source", "clause"} else missing
    assert any(reason in message for message in rejected["errors"])


def test_unknown_clause_rejected_even_with_verbatim_quote_elsewhere(draft):
    """An unrecognised citation cannot be silently reassigned to a clause that contains the exact quote."""
    candidate = _candidate(clause="9.9")
    result = draft(candidate)
    assert result["rules"] == []
    rejected, = result["rejected"]
    assert rejected["candidate"] == candidate
    assert any("unknown clause" in message and "9.9" in message for message in rejected["errors"])
