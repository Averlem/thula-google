"""Letter lifecycle: generate (facts -> letter -> audit -> store), release, read aloud.

Status per (plan, person, language): draft -> ready | audit_failed -> released.
A letter is released only if it passed the Auditor AND the plan is approved by the Transfer Board.
Documents live in the "letters" collection, id "{plan_id}:{person_id}:{lang}".
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from thula.ai import get_ai
from thula.config import settings
from thula.letters.audit import audit_letter
from thula.letters.compose import LANGS, compose_letter
from thula.store import get_store, now_iso

FactsFn = Callable[[str, str], dict[str, Any]]
_AUDIO_DIR_OVERRIDE: Path | None = None


class LetterError(RuntimeError):
    pass


class NotReleasable(LetterError):
    pass


class ReadAloudUnavailable(LetterError):
    pass


def letter_id(plan_id: str, person_id: str, lang: str) -> str:
    return f"{plan_id}:{person_id}:{lang}"


def _default_facts(plan_id: str, person_id: str) -> dict[str, Any]:
    from thula.service.plans import letter_facts  # orchestrator-owned; imported lazily

    return letter_facts(get_store(), plan_id, person_id)


def _people(plan_id: str) -> list[str]:
    items = get_store().query("plan_items", [("plan_id", "==", plan_id)])
    return sorted({i["person_id"] for i in items})


def generate(plan_id: str, person_ids: list[str] | None = None, languages: list[str] | None = None, *,
             facts_fn: FactsFn | None = None, rephrase: bool = False) -> list[dict[str, Any]]:
    """Compose and audit letters. Default languages: the person's preferred language plus English."""
    facts_fn = facts_fn or _default_facts
    store = get_store()
    people = person_ids or _people(plan_id)
    if not people:
        raise LetterError(f"plan {plan_id} has no people to write to")
    out = []
    for pid in people:
        facts = facts_fn(plan_id, pid)
        langs = languages or sorted({facts.get("language_pref") or "en", "en"})
        for lang in langs:
            if lang not in LANGS:
                raise LetterError(f"unsupported language {lang}")
            letter, audit, rejected = compose_audited(facts, lang, rephrase=rephrase)
            doc = letter.to_dict() | {
                "phrasing_rejected": rejected,
                "status": "ready" if audit["pass"] else "audit_failed",
                "audit": audit, "facts_digest": _digest(facts), "plan_status_at_generation": facts.get("plan_status"),
                "created_at": now_iso(), "released_at": None, "ai_mode": "live" if get_ai().live else "stub",
            }
            store.put("letters", letter_id(plan_id, pid, lang), doc)
            out.append(doc | {"id": letter_id(plan_id, pid, lang)})
    return out


def compose_audited(facts: dict[str, Any], lang: str, *, rephrase: bool = False) -> tuple[Any, dict[str, Any], Any]:
    """Compose and audit a letter. If Gemini's rephrasing fails the audit, the template letter is audited and used
    instead: the teacher still gets a faithful letter, and the rejected phrasing's failures are returned (live
    evaluation, 9 Dec 2026: 7 of 24 rephrased letters failed, e.g. "rest assured" read as an outcome promise)."""
    letter = compose_letter(facts, lang, rephrase=rephrase)
    audit = audit_letter(letter, facts)
    if audit["pass"] or getattr(letter, "phrasing", None) != "gemini":
        return letter, audit, None
    plain = compose_letter(facts, lang, rephrase=False)
    plain_audit = audit_letter(plain, facts)
    return plain, plain_audit, {"failures": audit["failures"]}


def release(plan_id: str, actor: str) -> dict[str, Any]:
    """Release every audited letter of an approved plan. Letters that failed the audit stay blocked."""
    store = get_store()
    plan = store.get("plans", plan_id)
    if not plan or plan.get("status") != "approved":
        raise NotReleasable("the Transfer Board must approve the plan before letters are released")
    released, blocked = 0, 0
    for doc in store.query("letters", [("plan_id", "==", plan_id)]):
        if doc["status"] == "ready":
            store.put("letters", doc["id"], {"status": "released", "released_at": now_iso()}, merge=True)
            released += 1
        elif doc["status"] == "audit_failed":
            blocked += 1
    store.audit(actor, "letters.release", plan_id, {"released": released, "blocked": blocked})
    return {"plan_id": plan_id, "released": released, "blocked_by_audit": blocked}


def get_letter(plan_id: str, person_id: str, lang: str) -> dict[str, Any] | None:
    return get_store().get("letters", letter_id(plan_id, person_id, lang))


def latest_plan_with_letter(person_id: str, lang: str, released_only: bool) -> dict[str, Any] | None:
    rows = get_store().query("letters", [("person_id", "==", person_id), ("language", "==", lang)])
    if released_only:
        rows = [r for r in rows if r["status"] == "released"]
    rows.sort(key=lambda r: r.get("released_at") or r.get("created_at") or "", reverse=True)
    return rows[0] if rows else None


def audio_dir() -> Path:
    return _AUDIO_DIR_OVERRIDE or (settings().local_data_dir / "audio")


def audio(doc: dict[str, Any]) -> tuple[bytes, str]:
    """Read-aloud audio for a letter, cached by content hash. Sinhala Gemini-TTS is in preview: on failure the
    caller shows the text instead (project doc §5.2)."""
    text, lang = doc["text"], doc["language"]
    key = hashlib.sha256(f"{lang}\n{text}".encode()).hexdigest()[:24]
    d = audio_dir()
    for ext, mime in ((".mp3", "audio/mpeg"), (".wav", "audio/wav")):
        f = d / f"{key}{ext}"
        if f.exists():
            return f.read_bytes(), mime
    try:
        data, mime = get_ai().tts(text, lang)
    except Exception as e:  # noqa: BLE001
        raise ReadAloudUnavailable(f"read-aloud unavailable for '{lang}': {e}") from e
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{key}{'.mp3' if mime == 'audio/mpeg' else '.wav'}").write_bytes(data)
    return data, mime


def _digest(facts: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
