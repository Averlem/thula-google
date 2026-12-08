"""OCR of circulars into pages of lines with normalised bounding boxes.

Engines
- "documentai": Document AI Enterprise OCR (layout boxes -> clause highlighting). Live only.
- "gemini":     Gemini reads each rendered page image (project doc §5.2 compares it with Document AI per
                language). No layout boxes: bbox is null, so highlighting falls back to page-level.
- "fixture":    a checked-in transcription (stub/local mode and OCR ground truth).

Output shape (also the shape of the fixtures in data/circulars/*.pages.json):
    {"document", "circular_no", "language", "source", "pages": [
        {"page": 1, "width": float|None, "height": float|None,
         "lines": [{"text": str, "bbox": [x0, y0, x1, y1] | None, "kind"?: "table_row"}]}]}
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from thula.config import REPO, settings

FIXTURES = REPO / "data" / "circulars"

# Zero-width and joiner characters are meaningful in Sinhala (ZWJ forms conjuncts): keep U+200D, drop the rest.
_DROP = dict.fromkeys(map(ord, "​‌﻿­"))
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})

SINHALA = re.compile(r"[඀-෿]")
TAMIL = re.compile(r"[஀-௿]")
# Legacy Sinhala/Tamil fonts (FM Abhaya, Kaputa, Bamini ...) map glyphs onto Latin-1 code points, so text that
# should be Sinhala/Tamil comes out as dense runs of accented Latin and punctuation.
_LEGACY_CHARS = re.compile(r"[À-ÿ¡-¿`~\^\{\}\|\\]")


def normalise(text: str) -> str:
    """Unicode NFC, drop invisible characters (keeping ZWJ), collapse whitespace."""
    t = unicodedata.normalize("NFC", text).translate(_DROP)
    return re.sub(r"\s+", " ", t).strip()


def normalise_for_match(text: str) -> str:
    """Looser form used to compare quotes with source text: also folds quotes and dashes, lower-cases."""
    return normalise(text).translate(_QUOTES).lower()


def detect_legacy_font(text: str, expected_language: str) -> dict[str, Any]:
    """Heuristic: does this text look like legacy-font Sinhala/Tamil rather than Unicode?

    Returns {"legacy": bool, "script_ratio": float, "latin1_ratio": float}. For an 'si'/'ta' document, real
    Unicode text has a high share of that script; legacy-font text has almost none and many Latin-1 symbols.
    """
    letters = [c for c in text if not c.isspace() and not c.isdigit()]
    if not letters or expected_language not in ("si", "ta"):
        return {"legacy": False, "script_ratio": 0.0, "latin1_ratio": 0.0}
    script = SINHALA if expected_language == "si" else TAMIL
    sr = sum(1 for c in letters if script.match(c)) / len(letters)
    lr = sum(1 for c in letters if _LEGACY_CHARS.match(c)) / len(letters)
    return {"legacy": sr < 0.2 and lr > 0.05, "script_ratio": round(sr, 3), "latin1_ratio": round(lr, 3)}


# --------------------------------------------------------------------------- fixture


def fixture_path(circular_no: str, language: str) -> Path:
    return FIXTURES / f"NTTP-{circular_no.replace('/', '-')}-{language}.pages.json"


def load_fixture(path: Path) -> dict[str, Any]:
    doc = json.loads(path.read_text("utf-8"))
    for pg in doc["pages"]:
        for ln in pg["lines"]:
            ln["text"] = normalise(ln["text"])
    return doc


# --------------------------------------------------------------------------- Document AI


def _processor_name() -> str:
    s = settings()
    if not s.documentai_processor:
        raise RuntimeError("THULA_DOCAI_PROCESSOR is not set (Terraform output of the Document AI processor)")
    if s.documentai_processor.startswith("projects/"):
        return s.documentai_processor
    return f"projects/{s.project}/locations/{s.documentai_location}/processors/{s.documentai_processor}"


def documentai_ocr(pdf: bytes, language: str, *, mime: str = "application/pdf") -> dict[str, Any]:
    """Online processing with the Enterprise Document OCR processor (<= 15 pages per request)."""
    from google.api_core.client_options import ClientOptions
    from google.cloud import documentai_v1 as documentai

    s = settings()
    client = documentai.DocumentProcessorServiceClient(
        client_options=ClientOptions(api_endpoint=f"{s.documentai_location}-documentai.googleapis.com"))
    hints = {"si": ["si"], "ta": ["ta"], "en": ["en"]}.get(language, [])
    req = documentai.ProcessRequest(
        name=_processor_name(),
        raw_document=documentai.RawDocument(content=pdf, mime_type=mime),
        process_options=documentai.ProcessOptions(
            ocr_config=documentai.OcrConfig(hints=documentai.OcrConfig.Hints(language_hints=hints))),
        skip_human_review=True,
    )
    result = client.process_document(request=req)
    return document_to_pages(result.document)


def _anchor_text(full: str, anchor) -> str:
    return "".join(full[int(seg.start_index or 0):int(seg.end_index)] for seg in anchor.text_segments)


def _bbox(poly, width: float | None, height: float | None) -> list[float] | None:
    nv = list(poly.normalized_vertices)
    if nv:
        xs, ys = [v.x for v in nv], [v.y for v in nv]
    elif poly.vertices and width and height:
        xs, ys = [v.x / width for v in poly.vertices], [v.y / height for v in poly.vertices]
    else:
        return None
    return [round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4)]


def document_to_pages(doc) -> dict[str, Any]:
    """Convert a documentai.Document into the pages/lines shape. Lines inside detected tables get kind=table_row."""
    pages = []
    for pg in doc.pages:
        w, h = (pg.dimension.width or None), (pg.dimension.height or None)
        table_boxes = []
        for tb in pg.tables:
            b = _bbox(tb.layout.bounding_poly, w, h)
            if b:
                table_boxes.append(b)
        lines = []
        for ln in pg.lines:
            text = normalise(_anchor_text(doc.text, ln.layout.text_anchor))
            if not text:
                continue
            b = _bbox(ln.layout.bounding_poly, w, h)
            item: dict[str, Any] = {"text": text, "bbox": b, "confidence": round(float(ln.layout.confidence or 0), 3)}
            if b and any(_inside(b, t) for t in table_boxes):
                item["kind"] = "table_row"
            lines.append(item)
        pages.append({"page": int(pg.page_number), "width": w, "height": h, "lines": lines})
    return {"pages": pages, "source": "Document AI OCR"}


def _inside(b: list[float], outer: list[float], tol: float = 0.005) -> bool:
    return b[0] >= outer[0] - tol and b[1] >= outer[1] - tol and b[2] <= outer[2] + tol and b[3] <= outer[3] + tol


# --------------------------------------------------------------------------- Gemini page reading


def render_pages(pdf_path: Path, dpi: int = 200) -> list[Path]:
    """Render each PDF page to PNG with poppler's pdftoppm."""
    out = Path(tempfile.mkdtemp(prefix="thula-ocr-"))
    subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(pdf_path), str(out / "p")], check=True,
                   capture_output=True)
    return sorted(out.glob("p-*.png"), key=lambda p: int(p.stem.split("-")[-1]))


def gemini_ocr(pdf_path: Path, language: str) -> dict[str, Any]:
    from thula.ai import get_ai

    ai = get_ai()
    hint = {"si": "Sinhala", "ta": "Tamil", "en": "English"}.get(language, language)
    pages = []
    for i, png in enumerate(render_pages(pdf_path), start=1):
        text = ai.ocr_image("ocr_page", png.read_bytes(), "image/png", hint)
        lines = [{"text": normalise(t), "bbox": None} for t in text.splitlines() if normalise(t)]
        pages.append({"page": i, "width": None, "height": None, "lines": lines})
    return {"pages": pages, "source": "Gemini page reading (no layout boxes)"}


# --------------------------------------------------------------------------- entry point


def ocr_circular(pdf_path: Path, *, language: str, circular_no: str, document: str,
                 engine: str | None = None) -> dict[str, Any]:
    """OCR a circular PDF. engine=None picks fixture in stub mode, Document AI in live mode."""
    s = settings()
    engine = engine or ("documentai" if s.ai_live else "fixture")
    if engine == "fixture":
        fx = fixture_path(circular_no, language)
        if not fx.exists():
            raise FileNotFoundError(f"no transcription fixture for {circular_no} ({language}); run live OCR")
        out = load_fixture(fx)
    elif engine == "documentai":
        out = documentai_ocr(Path(pdf_path).read_bytes(), language)
    elif engine == "gemini":
        out = gemini_ocr(Path(pdf_path), language)
    else:
        raise ValueError(f"unknown OCR engine {engine}")
    out.update({"document": document, "circular_no": circular_no, "language": language, "engine": engine})
    full = " ".join(ln["text"] for pg in out["pages"] for ln in pg["lines"])
    out["legacy_font"] = detect_legacy_font(full, language)
    return out


def character_error_rate(hyp: str, ref: str) -> float:
    """CER = edit distance / reference length, on normalised text (for the OCR comparison in eval)."""
    from rapidfuzz.distance import Levenshtein

    h, r = normalise(hyp), normalise(ref)
    return Levenshtein.distance(h, r) / max(1, len(r))
