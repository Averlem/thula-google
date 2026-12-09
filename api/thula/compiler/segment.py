"""Split OCR pages into numbered clauses (1, 1.1, 2.4 (ii), 3.4 (vii) ...).

Circulars mix real clause headers with numbered lists ("1.Auditor General", "2. Children") and cross-references
("para 3.5 in Chapter III"). Headers are therefore accepted only when they continue the numbering:
- top level "N." must be the next number, and must not sit in a run of enumerated lines (a list);
- "N.M" must be the next sub-number under N (small gaps allowed for OCR misses), or "N+1.1";
- roman items "i", "(ii)" ... must count up from i under the current N.M. They become sub-clauses only if the
  items are substantive (median > 60 characters); short items ("i More popular schools") stay in the parent.
Lines marked kind=table_row never start a clause. Text after a distribution-list marker ("Copies :") is dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"]

# A clause starts with its number followed by a capital letter, or by a Sinhala or Tamil letter (no case there):
# the same circular is issued in English, Sinhala and Tamil, and Document AI returns Unicode for all three.
_START = "A-Z\u0D80-\u0DFF\u0B80-\u0BFF"
_TOP = re.compile(rf"^(\d{{1,2}})\s*\.\s*(?=[{_START}(])")
_SUB = re.compile(r"^(\d{1,2})\.(\d{1,2})\.?(?=\s|$)")
# A roman item may also start with a number ("(i) 55 வயதை..." = "(i) teachers over 55", Tamil 3.4).
_ROMAN = re.compile(r"^\(?(" + "|".join(sorted(ROMAN, key=len, reverse=True)) + rf")\)?\.?(?:\s+|$)(?=[{_START}0-9]|$)")
_ENUM = re.compile(rf"^\d{{1,2}}\s*\.?\s*[{_START}]")
_END = re.compile(r"^(copies|copy to)\s*:", re.I)


@dataclass
class _Clause:
    clause: str
    lines: list[tuple[int, int, dict[str, Any]]] = field(default_factory=list)  # (page, index, line)
    roman_parent: str | None = None


def segment(ocr: dict[str, Any]) -> list[dict[str, Any]]:
    flat: list[tuple[int, int, dict[str, Any]]] = []
    for pg in ocr["pages"]:
        for i, ln in enumerate(pg["lines"]):
            flat.append((pg["page"], i, ln))
    end = next((k for k, (_, _, ln) in enumerate(flat) if _END.match(ln["text"])), len(flat))
    flat = flat[:end]

    clauses: list[_Clause] = [_Clause("preamble")]
    top, sub, roman = 0, 0, 0
    for k, (page, idx, ln) in enumerate(flat):
        text = ln["text"].strip()
        if ln.get("kind") == "table_row" or not text:
            clauses[-1].lines.append((page, idx, ln))
            continue
        m_sub, m_top, m_rom = _SUB.match(text), _TOP.match(text), _ROMAN.match(text)
        new: str | None = None
        parent: str | None = None
        if m_sub:
            n, s = int(m_sub.group(1)), int(m_sub.group(2))
            if (n == top and sub < s <= sub + 2) or (n == top + 1 and s == 1):
                top, sub, roman = n, s, 0
                new = f"{n}.{s}"
        elif m_top and int(m_top.group(1)) == top + 1 and not _in_list(flat, k):
            top, sub, roman = top + 1, 0, 0
            new = str(top)
        elif m_rom and sub and ROMAN.index(m_rom.group(1)) == roman:
            roman += 1
            parent = f"{top}.{sub}"
            new = f"{parent} ({ROMAN[roman - 1]})"
        if new:
            clauses.append(_Clause(new, roman_parent=parent))
        clauses[-1].lines.append((page, idx, ln))

    clauses = _fold_short_items(clauses)
    meta = {"language": ocr.get("language"), "circular_no": ocr.get("circular_no"), "document": ocr.get("document")}
    out = []
    for c in clauses:
        if not c.lines:
            continue
        first_page = c.lines[0][0]
        boxes = [ln.get("bbox") for p, _, ln in c.lines if p == first_page and ln.get("bbox")]
        out.append({
            "clause": c.clause,
            "title": c.lines[0][2]["text"],
            "page": first_page,
            "pages": sorted({p for p, _, _ in c.lines}),
            "text": " ".join(ln["text"].strip() for _, _, ln in c.lines).strip(),
            "bbox": _union(boxes) if boxes else None,
            "line_refs": [[p, i] for p, i, _ in c.lines],
            **meta,
        })
    return out


def _in_list(flat: list, k: int) -> bool:
    """A candidate top-level header with an enumerated neighbour line is a list item, not a header."""
    for j in (k - 1, k + 1):
        if 0 <= j < len(flat) and flat[j][2].get("kind") != "table_row" and _ENUM.match(flat[j][2]["text"].strip()):
            return True
    return False


def _fold_short_items(clauses: list[_Clause]) -> list[_Clause]:
    """Merge roman items back into their parent when they are just a short list."""
    out: list[_Clause] = []
    groups: dict[str, list[_Clause]] = {}
    for c in clauses:
        if c.roman_parent:
            groups.setdefault(c.roman_parent, []).append(c)
    for c in clauses:
        if c.roman_parent:
            items = groups[c.roman_parent]
            lens = sorted(len(" ".join(ln["text"] for _, _, ln in it.lines)) for it in items)
            median = lens[len(lens) // 2]
            if median <= 60:
                parent = next(p for p in reversed(out) if p.clause == c.roman_parent)
                parent.lines.extend(c.lines)
                continue
        out.append(c)
    return out


def _union(boxes: list[list[float]]) -> list[float]:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
