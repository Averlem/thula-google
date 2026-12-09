"""Personal-data redaction and reason classification, inside our project, before any text reaches Gemini.

Two layers, merged:
1. Rules (always on): Sri Lankan NIC (old 9 digits + V/X, new 12 digits), phone numbers, emails, plus
   heuristics for self-introduced names, street addresses and medical terms in si / ta / en.
2. The Gemma guard service (THULA_GUARD_URL) for names, addresses and medical details the rules miss, and for
   the reason category. If the guard is unset or unreachable, the rule layer + keyword classifier is used and
   the result says so (`guard: "fallback"`).

Outputs never carry the raw values: callers get redacted text, per-label counts and a reason category.
Nothing here logs text.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from thula.config import settings

log = logging.getLogger("thula.intake.redact")

LABELS = ("NIC", "PHONE", "EMAIL", "NAME", "ADDRESS", "MEDICAL")
_PRIORITY = {"NIC": 6, "PHONE": 5, "EMAIL": 4, "MEDICAL": 3, "ADDRESS": 2, "NAME": 1}

# Old NIC: YY + day-of-year (001-366, +500 for women) + 4 digits + V/X  -> 9 digits + letter.
NIC_OLD = re.compile(r"(?<![\dA-Za-z])\d{2}[0-8]\d{6}[VvXx](?![A-Za-z\d])")
# New NIC (2016+): YYYY (19xx/20xx) + day-of-year (3) + 5 digits -> 12 digits.
NIC_NEW = re.compile(r"(?<!\d)(?:19|20)\d{2}[0-8]\d{7}(?!\d)")
# Phones: +94 / 0094 / 0, then 2 + 3 + 4 digits, optional spaces or dashes.
PHONE = re.compile(r"(?<![\d+])(?:\+94|0094|0)[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{4}(?!\d)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ADDRESS = re.compile(r"\b(?:No\.?|Number|අංක|இல\.?)\s*\d+[A-Za-z]?(?:/\d+)?\s*,\s*[^,\n.]{2,40}(?:,\s*[^,\n.]{2,40})?",
                     re.IGNORECASE)

_HONORIFIC = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Rev)\.?\s+((?:[A-Z]\.\s*){0,3}[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")
_SELF_EN = re.compile(r"\b(?:[Mm]y name is|I am|I'm)\s+((?:[A-Z]\.\s*){0,3}[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")
_SELF_SI = re.compile(r"මගේ\s+නම\s+([^\s,.:;!?]+(?:\s+[^\s,.:;!?]+)?)")
_SELF_TA = re.compile(r"என்\s+பெயர்\s+([^\s,.:;!?]+(?:\s+[^\s,.:;!?]+)?)")
_NOT_A_PERSON = re.compile(r"(?i)vidyalaya|college|school|m\.?v\.?|tamil|teacher|transfer|zonal|office|"
                           r"පාසල|විද්‍යාල|பாடசாலை|வித்தியாலய|ஆசிரியர்")

MEDICAL_TERMS = {
    "en": ["diabetes", "asthma", "heart disease", "heart condition", "cancer", "kidney disease", "epilepsy",
           "surgery", "pregnant", "pregnancy", "disability", "paralysis", "dialysis", "chemotherapy"],
    "si": ["දියවැඩියා", "ඇදුම", "හෘද රෝග", "පිළිකා", "වකුගඩු රෝග", "ශල්‍යකර්ම", "ගර්භණී", "ආබාධ"],
    "ta": ["நீரிழிவு", "ஆஸ்துமா", "இதய நோய்", "புற்றுநோய்", "சிறுநீரக நோய்", "அறுவை சிகிச்சை", "கர்ப்ப", "ஊனம்"],
}

REASON_KEYWORDS = {
    "medical": ["medical", "illness", "sick", "treatment", "hospital", "doctor", "medical board", *MEDICAL_TERMS["en"],
                "රෝග", "වෛද්‍ය", "රෝහල", "ප්‍රතිකාර", *MEDICAL_TERMS["si"],
                "நோய்", "மருத்துவ", "வைத்தியசாலை", "சிகிச்சை", *MEDICAL_TERMS["ta"]],
    "spouse": ["husband", "wife", "spouse", "married", "සැමියා", "බිරිඳ", "කලත්‍ර", "கணவர்", "மனைவி", "வாழ்க்கைத் துணை"],
    "children_schooling": ["children", "child's school", "my son", "my daughter", "kids", "දරුවන්", "දරුවා", "පුතා", "දුව",
                           "பிள்ளை", "குழந்தை", "மகன்", "மகள்"],
    "hardship_service": ["difficult school", "hardship", "remote school", "very difficult", "estate school",
                         "දුෂ්කර", "கஷ்டப் பிரதேச", "கஷ்ட", "பின்தங்கிய"],
}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    label: str


@dataclass
class Redaction:
    text: str  # redacted text: safe to send to Gemini and to store
    counts: dict[str, int]  # entities found per label (no values)
    reason_category: str
    reason_source: str  # guard | keywords
    guard: str  # used | fallback | disabled
    model: str | None = None
    spans: list[Span] = field(default_factory=list, repr=False)  # offsets into the raw text; never persisted

    def public(self) -> dict[str, Any]:
        return {"text": self.text, "counts": self.counts, "reason_category": self.reason_category,
                "reason_source": self.reason_source, "guard": self.guard, "model": self.model}


# --------------------------------------------------------------------------- rule layer


def rule_spans(text: str) -> list[Span]:
    spans: list[Span] = []
    for rx, label in ((NIC_NEW, "NIC"), (NIC_OLD, "NIC"), (PHONE, "PHONE"), (EMAIL, "EMAIL"), (ADDRESS, "ADDRESS")):
        spans += [Span(m.start(), m.end(), label) for m in rx.finditer(text)]
    for rx in (_HONORIFIC, _SELF_EN, _SELF_SI, _SELF_TA):
        for m in rx.finditer(text):
            name = m.group(1)
            if name and not _NOT_A_PERSON.search(name):
                spans.append(Span(m.start(1), m.end(1), "NAME"))
    low = text.lower()
    for terms in MEDICAL_TERMS.values():
        for term in terms:
            start = 0
            while (i := low.find(term.lower(), start)) >= 0:
                spans.append(Span(i, i + len(term), "MEDICAL"))
                start = i + len(term)
    return spans


def classify_reason_keywords(text: str) -> str:
    low = text.lower()
    scores = {cat: sum(low.count(k.lower()) for k in kws) for cat, kws in REASON_KEYWORDS.items()}
    best = max(scores.items(), key=lambda kv: (kv[1], -list(REASON_KEYWORDS).index(kv[0])))
    return best[0] if best[1] > 0 else "other"


def merge_spans(spans: list[Span]) -> list[Span]:
    """Union overlapping spans; the merged span keeps the highest-priority label."""
    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (s.start, -s.end)):
        if out and s.start < out[-1].end:
            last = out[-1]
            label = last.label if _PRIORITY[last.label] >= _PRIORITY[s.label] else s.label
            out[-1] = Span(last.start, max(last.end, s.end), label)
        else:
            out.append(s)
    return out


def apply_redaction(text: str, spans: list[Span]) -> str:
    parts, pos = [], 0
    for s in spans:
        parts.append(text[pos:s.start])
        parts.append(f"[{s.label}]")
        pos = s.end
    parts.append(text[pos:])
    return "".join(parts)


def locate(text: str, value: str, label: str) -> list[Span]:
    """Turn an entity string from the guard model into spans (all occurrences)."""
    value = value.strip()
    if len(value) < 2:
        return []
    out, start = [], 0
    while (i := text.find(value, start)) >= 0:
        out.append(Span(i, i + len(value), label))
        start = i + len(value)
    return out


# --------------------------------------------------------------------------- guard client


class GuardUnavailable(RuntimeError):
    pass


def call_guard(text: str, language: str, url: str, timeout: float = 90.0) -> dict[str, Any]:
    """POST {url}/redact. In the cloud the call carries a Google ID token for the guard's Cloud Run service."""
    import httpx

    headers = {}
    if url.startswith("https://"):
        try:
            import google.auth.transport.requests
            import google.oauth2.id_token

            tok = google.oauth2.id_token.fetch_id_token(google.auth.transport.requests.Request(), url)
            headers["Authorization"] = f"Bearer {tok}"
        except Exception as e:  # noqa: BLE001
            raise GuardUnavailable(f"id token: {type(e).__name__}") from None
    try:
        r = httpx.post(f"{url.rstrip('/')}/redact", json={"text": text, "language": language},
                       headers=headers, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001 - never include the payload in the error
        raise GuardUnavailable(type(e).__name__) from None


def redact(text: str, language: str = "en", *, guard_url: str | None = None, use_guard: bool = True) -> Redaction:
    spans = rule_spans(text)
    url = settings().guard_url if guard_url is None else guard_url
    reason, reason_src, guard_state, model = classify_reason_keywords(text), "keywords", "disabled", None
    if use_guard and url:
        try:
            g = call_guard(text, language, url)
            model = g.get("model")
            # The service answers even when its model did not (model "fallback:rules": rules and keywords only), and
            # that must not be reported as the model's work.
            by_model = bool(model) and not str(model).startswith("fallback")
            for s in g.get("spans", []):
                if s.get("label") in LABELS and 0 <= s["start"] < s["end"] <= len(text):
                    spans.append(Span(int(s["start"]), int(s["end"]), s["label"]))
            if by_model and g.get("reason_category") in ("medical", "spouse", "hardship_service", "children_schooling",
                                                         "other"):
                reason, reason_src = g["reason_category"], "guard"
            guard_state = "used" if by_model else "fallback"
        except GuardUnavailable as e:
            log.warning("guard unavailable (%s); rule layer only", e)
            guard_state = "fallback"
    merged = merge_spans(spans)
    counts = {lab: 0 for lab in LABELS}
    for s in merged:
        counts[s.label] += 1
    return Redaction(apply_redaction(text, merged), counts, reason, reason_src, guard_state, model, merged)
