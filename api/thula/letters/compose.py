"""Explainer: LetterFacts -> letter segments with machine-checkable claims.

A letter is a list of segments: {key, text, claims:[{fact_path, value, display}]}.
Every factual token in the text (school, zone, rank, rule id, quote, number) comes from a claim whose value is
read from LetterFacts at `fact_path`; `display` is what the reader sees (e.g. a translated subject label).
The Auditor re-checks every claim and every name/number/rule id in the text against the facts.

Templates exist in en, si, ta. The Sinhala and Tamil templates are machine-drafted and must be reviewed by a
native speaker (letter documents carry language_review="needs_native_review").
Optional Gemini rephrasing (task "letter_phrasing") may smooth the wording but must keep every claim display
verbatim; any segment that loses a token falls back to the template text.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from thula.ai import get_ai, register_stub
from thula.letters import glossary as g

LANGS = ("en", "si", "ta")

# --------------------------------------------------------------------------- templates

T: dict[str, dict[str, str]] = {
    "en": {
        "granted": "Decision: you are transferred to {new_school} ({new_zone} zone). This was your preference number {rank}.",
        "not_granted": "Decision: your transfer request could not be granted in this plan. You remain at {current_school} ({current_zone} zone).",
        "stay_no_request": "Decision: no transfer request was received from you, so you remain at {current_school} ({current_zone} zone).",
        "placed_recruit": "Decision: you are appointed to {new_school} ({new_zone} zone) as a teacher of {subject}, {medium}.",
        "unplaced_recruit": "Decision: no eligible post for {subject}, {medium} was available for your first appointment in this plan. The Zonal Education Office will inform you of the next step.",
        "reasons_intro": "Rules applied:",
        "rule": '{rule_id} - {document}, clause {clause}: "{quote}"',
        "ruled_out": "Your preference number {rank}, {school}, was not possible under rule {rule_id}: {reason}.",
        "ruled_out_noreason": "Your preference number {rank}, {school}, was not possible under rule {rule_id}.",
        "blocked_capacity": "Your preference number {rank}, {school}, had no free place for your subject and medium, and no teacher there was leaving. Placing you there would have created an excess of teachers, which rule {rule_id} does not allow.",
        "cost_fill": "Your preference number {rank}, {school}, was allowed by the rules. Granting it would have left these classrooms without a teacher: {posts}.",
        "cost_fill_post": "{subject}, {medium} at {school} ({places} place)",
        "cost_release": "Your preference number {rank}, {school}, was allowed by the rules. Granting it would have stopped {n} other teachers from receiving their transfer.",
        "cost_respect": "Your preference number {rank}, {school}, was allowed by the rules. Granting it would have given other teachers worse matches to their preferences or longer journeys.",
        "chain": "Your move is part of a replacement chain of {length} moves (you are move {position}). This chain releases {released} teachers from long service in one school.",
        "appeal": "If you disagree with this decision, you may appeal within {days} days to the {route} ({ref}).",
        "closing": "This plan was prepared with Thula, a decision-support tool. The Transfer Board made this decision; AI did not decide.",
    },
    "si": {
        "granted": "තීරණය: ඔබ {new_school} ({new_zone} කලාපය) වෙත ස්ථාන මාරු කර ඇත. මෙය ඔබගේ {rank} වන මනාපයයි.",
        "not_granted": "තීරණය: මෙම සැලැස්මේ ඔබගේ ස්ථාන මාරු ඉල්ලීම ලබා දිය නොහැකි විය. ඔබ {current_school} ({current_zone} කලාපය) හි රැඳී සිටියි.",
        "stay_no_request": "තීරණය: ඔබගෙන් ස්ථාන මාරු ඉල්ලීමක් නොලැබුණු බැවින්, ඔබ {current_school} ({current_zone} කලාපය) හි රැඳී සිටියි.",
        "placed_recruit": "තීරණය: ඔබ {subject}, {medium} ගුරුවරයෙකු ලෙස {new_school} ({new_zone} කලාපය) වෙත පත් කර ඇත.",
        "unplaced_recruit": "තීරණය: මෙම සැලැස්මේ ඔබගේ පළමු පත්වීම සඳහා {subject}, {medium} සුදුසු තනතුරක් නොතිබුණි. ඊළඟ පියවර කලාප අධ්‍යාපන කාර්යාලය ඔබට දන්වනු ඇත.",
        "reasons_intro": "අදාළ කළ නීති:",
        "rule": '{rule_id} - {document}, වගන්තිය {clause}: "{quote}" (මුල් ඉංග්‍රීසි පාඨය)',
        "ruled_out": "ඔබගේ {rank} වන මනාපය වූ {school}, {rule_id} නීතිය යටතේ කළ නොහැකි විය.",
        "ruled_out_noreason": "ඔබගේ {rank} වන මනාපය වූ {school}, {rule_id} නීතිය යටතේ කළ නොහැකි විය.",
        "blocked_capacity": "ඔබගේ {rank} වන මනාපය වූ {school} හි ඔබගේ විෂයට හා මාධ්‍යයට පුරප්පාඩුවක් නොතිබූ අතර, එහි කිසිදු ගුරුවරයෙකු ඉවත් නොවීය. ඔබව එහි පත් කිරීමෙන් අතිරික්ත ගුරුවරුන් ඇති වන අතර, {rule_id} නීතිය එයට ඉඩ නොදේ.",
        "cost_fill": "ඔබගේ {rank} වන මනාපය වූ {school} නීති අනුව අවසර ලත් එකකි. නමුත් එය ලබා දුන්නේ නම්, පහත පන්ති ගුරුවරයෙකු නොමැතිව පවතිනු ඇත: {posts}.",
        "cost_fill_post": "{school} හි {subject}, {medium} (ස්ථාන {places})",
        "cost_release": "ඔබගේ {rank} වන මනාපය වූ {school} නීති අනුව අවසර ලත් එකකි. නමුත් එය ලබා දුන්නේ නම්, තවත් ගුරුවරුන් {n} දෙනෙකුට ඔවුන්ගේ ස්ථාන මාරුව අහිමි වනු ඇත.",
        "cost_respect": "ඔබගේ {rank} වන මනාපය වූ {school} නීති අනුව අවසර ලත් එකකි. නමුත් එය ලබා දුන්නේ නම්, අනෙක් ගුරුවරුන්ට ඔවුන්ගේ මනාපවලට අඩු ගැළපීම් හෝ දිගු ගමන් ලැබෙනු ඇත.",
        "chain": "ඔබගේ ස්ථාන මාරුව මාරු {length}කින් යුත් ආදේශන දාමයක කොටසකි (ඔබ {position} වන මාරුවයි). මෙම දාමය එකම පාසලක දිගු කලක් සේවය කළ ගුරුවරුන් {released} දෙනෙකු නිදහස් කරයි.",
        "appeal": "ඔබ මෙම තීරණයට එකඟ නොවේ නම්, දින {days}ක් ඇතුළත {route} වෙත අභියාචනයක් ඉදිරිපත් කළ හැකිය ({ref}).",
        "closing": "මෙම සැලැස්ම තීරණ ගැනීමට සහාය වන මෙවලමක් වන තුලා (Thula) මගින් සකස් කරන ලදී. මෙම තීරණය ගත්තේ ස්ථාන මාරු මණ්ඩලයයි; කෘත්‍රිම බුද්ධිය තීරණය නොකළේය.",
    },
    "ta": {
        "granted": "தீர்மானம்: நீங்கள் {new_school} ({new_zone} வலயம்) பாடசாலைக்கு இடமாற்றம் செய்யப்பட்டுள்ளீர்கள். இது உங்கள் {rank} ஆவது விருப்பத்தெரிவு ஆகும்.",
        "not_granted": "தீர்மானம்: இந்தத் திட்டத்தில் உங்கள் இடமாற்றக் கோரிக்கையை வழங்க முடியவில்லை. நீங்கள் {current_school} ({current_zone} வலயம்) பாடசாலையிலேயே தொடர்ந்து பணியாற்றுவீர்கள்.",
        "stay_no_request": "தீர்மானம்: உங்களிடமிருந்து இடமாற்றக் கோரிக்கை எதுவும் கிடைக்கவில்லை. எனவே நீங்கள் {current_school} ({current_zone} வலயம்) பாடசாலையிலேயே தொடர்ந்து பணியாற்றுவீர்கள்.",
        "placed_recruit": "தீர்மானம்: நீங்கள் {subject}, {medium} ஆசிரியராக {new_school} ({new_zone} வலயம்) பாடசாலைக்கு நியமிக்கப்பட்டுள்ளீர்கள்.",
        "unplaced_recruit": "தீர்மானம்: இந்தத் திட்டத்தில் உங்கள் முதல் நியமனத்திற்கு {subject}, {medium} தகுதியான பதவி எதுவும் கிடைக்கவில்லை. அடுத்த நடவடிக்கை பற்றி வலயக் கல்வி அலுவலகம் உங்களுக்கு அறிவிக்கும்.",
        "reasons_intro": "பயன்படுத்தப்பட்ட விதிகள்:",
        "rule": '{rule_id} - {document}, பிரிவு {clause}: "{quote}" (மூல ஆங்கில வாசகம்)',
        "ruled_out": "உங்கள் {rank} ஆவது விருப்பத்தெரிவான {school}, {rule_id} விதியின் கீழ் சாத்தியமாகவில்லை.",
        "ruled_out_noreason": "உங்கள் {rank} ஆவது விருப்பத்தெரிவான {school}, {rule_id} விதியின் கீழ் சாத்தியமாகவில்லை.",
        "blocked_capacity": "உங்கள் {rank} ஆவது விருப்பத்தெரிவான {school} பாடசாலையில் உங்கள் பாடத்திற்கும் மொழிமூலத்திற்கும் வெற்றிடம் இருக்கவில்லை; அங்கிருந்து எந்த ஆசிரியரும் வெளியேறவுமில்லை. உங்களை அங்கு நியமித்தால் மேலதிக ஆசிரியர்கள் உருவாகுவர்; {rule_id} விதி அதை அனுமதிக்கவில்லை.",
        "cost_fill": "உங்கள் {rank} ஆவது விருப்பத்தெரிவான {school} விதிகளின்படி அனுமதிக்கப்பட்டது. ஆனால் அதை வழங்கியிருந்தால், பின்வரும் வகுப்பறைகள் ஆசிரியர் இன்றி இருந்திருக்கும்: {posts}.",
        "cost_fill_post": "{school} இல் {subject}, {medium} ({places} இடம்)",
        "cost_release": "உங்கள் {rank} ஆவது விருப்பத்தெரிவான {school} விதிகளின்படி அனுமதிக்கப்பட்டது. ஆனால் அதை வழங்கியிருந்தால், வேறு {n} ஆசிரியர்களுக்கு அவர்களின் இடமாற்றம் கிடைக்காமல் போயிருக்கும்.",
        "cost_respect": "உங்கள் {rank} ஆவது விருப்பத்தெரிவான {school} விதிகளின்படி அனுமதிக்கப்பட்டது. ஆனால் அதை வழங்கியிருந்தால், ஏனைய ஆசிரியர்களுக்கு அவர்களின் விருப்பங்களுக்குக் குறைவான பொருத்தமோ நீண்ட பயணமோ ஏற்பட்டிருக்கும்.",
        "chain": "உங்கள் இடமாற்றம் {length} இடமாற்றங்களைக் கொண்ட பதிலீட்டுச் சங்கிலியின் ஒரு பகுதியாகும் (நீங்கள் {position} ஆவது இடமாற்றம்). இச்சங்கிலி ஒரே பாடசாலையில் நீண்டகாலம் பணியாற்றிய {released} ஆசிரியர்களை விடுவிக்கிறது.",
        "appeal": "இத்தீர்மானத்துடன் நீங்கள் உடன்படாவிட்டால், {days} நாட்களுக்குள் {route} மேன்முறையீடு செய்யலாம் ({ref}).",
        "closing": "இத்திட்டம் தீர்மானம் எடுப்பதற்கு உதவும் கருவியான துலா (Thula) மூலம் தயாரிக்கப்பட்டது. இத்தீர்மானத்தை இடமாற்றச் சபையே எடுத்தது; செயற்கை நுண்ணறிவு தீர்மானிக்கவில்லை.",
    },
}

# --------------------------------------------------------------------------- data classes


@dataclass
class Claim:
    fact_path: str
    value: Any
    display: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Segment:
    key: str
    text: str
    claims: list[Claim] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "text": self.text, "claims": [c.to_dict() for c in self.claims]}


@dataclass
class Letter:
    plan_id: str
    person_id: str
    language: str
    segments: list[Segment]
    language_review: str
    phrasing: str = "template"  # template | gemini

    @property
    def text(self) -> str:
        return "\n\n".join(s.text for s in self.segments)

    def to_dict(self) -> dict[str, Any]:
        return {"plan_id": self.plan_id, "person_id": self.person_id, "language": self.language,
                "segments": [s.to_dict() for s in self.segments], "text": self.text,
                "language_review": self.language_review, "phrasing": self.phrasing}


# --------------------------------------------------------------------------- fact paths

_PATH = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]")


def get_path(facts: dict[str, Any], path: str) -> Any:
    """Resolve 'a.b[0].c' (and a trailing '.length' for list sizes). Raises KeyError if missing."""
    cur: Any = facts
    parts = path.split(".")
    for i, part in enumerate(parts):
        if part == "length" and i == len(parts) - 1 and isinstance(cur, list):
            return len(cur)
        for name, idx in _PATH.findall(part):
            if name:
                if not isinstance(cur, dict) or name not in cur:
                    raise KeyError(path)
                cur = cur[name]
            else:
                if not isinstance(cur, list) or int(idx) >= len(cur):
                    raise KeyError(path)
                cur = cur[int(idx)]
    return cur


class _Builder:
    """Fills a template while recording a claim for every placeholder backed by a fact."""

    def __init__(self, facts: dict[str, Any], lang: str) -> None:
        self.facts, self.lang = facts, lang

    def claim(self, path: str, display: str | None = None) -> Claim:
        value = get_path(self.facts, path)
        return Claim(path, value, display if display is not None else _fmt(value))

    def subject(self, path: str = "subject") -> Claim:
        v = get_path(self.facts, path)
        return Claim(path, v, g.subject_label(v, self.lang))

    def medium(self, path: str = "medium") -> Claim:
        v = get_path(self.facts, path)
        return Claim(path, v, g.medium_label(v, self.lang))

    def segment(self, key: str, template: str, **slots: Claim | str) -> Segment:
        claims = [c for c in slots.values() if isinstance(c, Claim)]
        text = template.format(**{k: (c.display if isinstance(c, Claim) else c) for k, c in slots.items()})
        return Segment(key, text, claims)


def _fmt(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# --------------------------------------------------------------------------- compose


def compose_letter(facts: dict[str, Any], lang: str, *, rephrase: bool = False) -> Letter:
    if lang not in LANGS:
        raise ValueError(f"unsupported language {lang}")
    t, b = T[lang], _Builder(facts, lang)
    segs: list[Segment] = [_decision(facts, t, b)]

    rules = facts.get("deciding_rules") or []
    if rules:
        segs.append(Segment("reasons_intro", t["reasons_intro"]))
        for i, _ in enumerate(rules):
            p = f"deciding_rules[{i}]"
            segs.append(b.segment(f"rule_{i}", t["rule"], rule_id=b.claim(f"{p}.rule_id"),
                                  document=b.claim(f"{p}.document"), clause=b.claim(f"{p}.clause"),
                                  quote=b.claim(f"{p}.quote")))

    why = _why_not(facts, t, b, lang)
    if why is not None:
        segs.append(why)

    if facts.get("chain"):
        segs.append(b.segment("chain", t["chain"], length=b.claim("chain.length"), position=b.claim("chain.position"),
                              released=b.claim("chain.teachers_released")))

    route = facts["appeal"]["route"]
    segs.append(b.segment("appeal", t["appeal"], days=b.claim("appeal.deadline_days"),
                          route=b.claim("appeal.route", route if lang == "en" else (g.phrase_for_english(route, lang) or route)),
                          ref=b.claim("appeal.rule_ref")))
    segs.append(Segment("closing", t["closing"]))

    letter = Letter(facts["plan_id"], facts["person_id"], lang, segs, g.review_status(lang))
    if rephrase:
        _rephrase(letter)
    return letter


def _decision(facts: dict[str, Any], t: dict[str, str], b: _Builder) -> Segment:
    o = facts["outcome"]
    if o == "granted":
        return b.segment("decision", t["granted"], new_school=b.claim("new_school.name"),
                         new_zone=b.claim("new_school.zone"), rank=b.claim("granted_rank"))
    if o in ("not_granted", "stay_no_request"):
        return b.segment("decision", t[o], current_school=b.claim("current_school.name"),
                         current_zone=b.claim("current_school.zone"))
    if o == "placed_recruit":
        return b.segment("decision", t[o], new_school=b.claim("new_school.name"), new_zone=b.claim("new_school.zone"),
                         subject=b.subject(), medium=b.medium())
    if o == "unplaced_recruit":
        return b.segment("decision", t[o], subject=b.subject(), medium=b.medium())
    raise ValueError(f"unknown outcome {o}")


def _pref_index(facts: dict[str, Any], rank: int | None, school_id: str | None) -> int | None:
    for i, p in enumerate(facts.get("preferences") or []):
        if (rank is not None and p.get("rank") == rank) or (rank is None and p.get("school_id") == school_id):
            return i
    return None


def _why_not(facts: dict[str, Any], t: dict[str, str], b: _Builder, lang: str) -> Segment | None:
    w = facts.get("why_not_first")
    if not w or w.get("answer") in (None, "granted", "no_request", "not_requested"):
        return None
    if facts.get("outcome") == "granted" and facts.get("granted_rank") == 1:
        return None
    i = _pref_index(facts, w.get("rank"), w.get("school_id"))
    school = b.claim(f"preferences[{i}].school_name") if i is not None else b.claim("why_not_first.school_id")
    rank = b.claim("why_not_first.rank") if w.get("rank") is not None else b.claim(f"preferences[{i}].rank")
    ans = w["answer"]
    if ans == "ruled_out":
        if lang == "en" and w.get("reason"):
            return b.segment("why_not", t["ruled_out"], rank=rank, school=school, rule_id=b.claim("why_not_first.rule_id"),
                             reason=b.claim("why_not_first.reason"))
        return b.segment("why_not", t["ruled_out_noreason"], rank=rank, school=school,
                         rule_id=b.claim("why_not_first.rule_id"))
    if ans == "blocked_capacity":
        return b.segment("why_not", t["blocked_capacity"], rank=rank, school=school,
                         rule_id=b.claim("why_not_first.rule_id"))
    if ans == "cost":
        stage = w.get("first_worse_stage")
        if stage == "fill_classrooms" and w.get("newly_empty_posts"):
            parts, claims = [], []
            for j, _ in enumerate(w["newly_empty_posts"]):
                p = f"why_not_first.newly_empty_posts[{j}]"
                seg = b.segment("post", t["cost_fill_post"], subject=b.subject(f"{p}.subject"),
                                medium=b.medium(f"{p}.medium"), school=b.claim(f"{p}.school"),
                                places=b.claim(f"{p}.places"))
                parts.append(seg.text)
                claims.extend(seg.claims)
            seg = b.segment("why_not", t["cost_fill"], rank=rank, school=school, posts="; ".join(parts))
            seg.claims.extend(claims)
            return seg
        if stage == "release_teachers":
            return b.segment("why_not", t["cost_release"], rank=rank, school=school,
                             n=b.claim("why_not_first.teachers_losing_transfer.length"))
        if stage == "respect_people":
            return b.segment("why_not", t["cost_respect"], rank=rank, school=school)
    return None


# --------------------------------------------------------------------------- optional Gemini phrasing

PHRASING_SCHEMA = {
    "type": "object",
    "properties": {"segments": {"type": "array", "items": {
        "type": "object", "properties": {"key": {"type": "string"}, "text": {"type": "string"}},
        "required": ["key", "text"]}}},
    "required": ["segments"],
}
_MARK = "SEGMENTS_JSON:"


def _rephrase(letter: Letter) -> None:
    from thula.letters.audit import PROMISES  # audit imports this module

    payload = [{"key": s.key, "text": s.text, "keep_verbatim": [c.display for c in s.claims]} for s in letter.segments]
    banned = ", ".join(f'"{w}"' for w in dict.fromkeys(PROMISES["en"] + PROMISES.get(letter.language, [])))
    prompt = (
        f"You polish official letters to teachers in language '{letter.language}'. For each segment, improve "
        "clarity and warmth for a teacher who may not be confident with official language. Rules: keep the "
        "meaning exactly; copy every string in keep_verbatim exactly as written; add no new facts, names, numbers, "
        "dates or promises; keep the same keys and order. Warmth must not become reassurance: do not say or imply "
        "that an appeal, a request or any later decision will succeed, and do not use these words or phrases, which "
        f"the letter check rejects as outcome promises: {banned} (this includes 'rest assured').\n"
        + _MARK + "\n" + json.dumps(payload, ensure_ascii=False))
    try:
        out = get_ai().generate_json("letter_phrasing", prompt, PHRASING_SCHEMA)
    except Exception:  # noqa: BLE001 - phrasing is optional; templates stand
        return
    by_key = {s.get("key"): s.get("text", "") for s in out.get("segments", [])}
    changed = False
    for s in letter.segments:
        new = by_key.get(s.key)
        if new and new != s.text and all(c.display in new for c in s.claims):
            s.text, changed = new, True
    if changed:
        letter.phrasing = "gemini"


def _stub_phrasing(prompt: str, schema: dict[str, Any] | None) -> dict[str, Any]:
    data = json.loads(prompt.split(_MARK, 1)[1])
    return {"segments": [{"key": d["key"], "text": d["text"]} for d in data]}


register_stub("letter_phrasing", _stub_phrasing)
