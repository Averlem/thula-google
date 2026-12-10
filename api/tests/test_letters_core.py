"""Letters: composition, the Auditor, mutation testing, glossary. Stub mode only (no network)."""

import os

os.environ.setdefault("THULA_MODE", "local")

import pytest  # noqa: E402

from thula.letters import glossary as g  # noqa: E402
from thula.letters.audit import audit_letter  # noqa: E402
from thula.letters.compose import LANGS, compose_letter, get_path  # noqa: E402
from thula.letters.fixtures import fixtures  # noqa: E402
from thula.letters.mutations import MUTATIONS  # noqa: E402

FX = fixtures()
CASES = [(n, lang) for n in FX for lang in LANGS]


@pytest.mark.parametrize("name,lang", CASES)
def test_every_fixture_letter_passes_audit(name, lang):
    facts = FX[name]
    letter = compose_letter(facts, lang)
    result = audit_letter(letter, facts)
    assert result["pass"], result["failures"]
    assert result["checked_claims"] > 0
    keys = [s.key for s in letter.segments]
    assert keys[0] == "decision" and keys[-2:] == ["appeal", "closing"]


@pytest.mark.parametrize("name,lang", CASES)
@pytest.mark.parametrize("mutation", sorted(MUTATIONS))
def test_auditor_catches_every_mutation(name, lang, mutation):
    facts = FX[name]
    good = compose_letter(facts, lang).to_dict()
    bad = MUTATIONS[mutation](good, facts)
    if bad is None:
        pytest.skip("mutation not applicable to this letter")
    assert not audit_letter(bad, facts)["pass"]


def test_kavitha_letter_content_en():
    t = compose_letter(FX["kavitha_chain_granted"], "en").text
    assert "NEWTON TAMIL V." in t and "preference number 1" in t
    assert "replacement chain of 3 moves" in t and "releases 2 teachers" in t
    assert '"In a very difficult or difficult school -03 years (Minimum)"' in t
    assert "AI did not decide" in t


def test_why_not_variants_en():
    t = compose_letter(FX["ruled_out_min_service"], "en").text
    assert "NTTP2007-3.2-min-service-difficult" in t and "HOLBROOK SINHALA V." in t
    t = compose_letter(FX["blocked_capacity"], "en").text
    assert "excess of teachers" in t and "KOTAGALA CAMBRIDGE COLLEGE" in t
    t = compose_letter(FX["cost_newly_empty"], "en").text
    assert "English, Sinhala medium at HOLBROOK SINHALA V. (1 place)" in t
    t = compose_letter(FX["cost_release"], "en").text
    assert "stopped 2 other teachers" in t


def test_si_ta_use_glossary_and_keep_names():
    t_ta = compose_letter(FX["recruit_placed"], "ta").text
    assert g.subject_label("al_maths", "ta") in t_ta and "WATAWALA TAMIL M.V." in t_ta
    t_si = compose_letter(FX["recruit_unplaced"], "si").text
    assert g.subject_label("ict", "si") in t_si and g.medium_label("si", "si") in t_si
    assert g.phrase_for_english("Appeal Board via the zonal office", "si") in compose_letter(FX["stay_no_request"], "si").text


def test_si_ta_flagged_for_native_review():
    assert compose_letter(FX["stay_no_request"], "si").language_review == "needs_native_review"
    assert compose_letter(FX["stay_no_request"], "ta").language_review == "needs_native_review"
    assert compose_letter(FX["stay_no_request"], "en").language_review == "source"
    assert all(row["review"] == "needs_native_review" for row in g.terms().values())


def test_back_translation_runs_for_si_ta_only():
    f = FX["kavitha_chain_granted"]
    assert audit_letter(compose_letter(f, "en"), f)["back_translation"]["skipped"]
    bt = audit_letter(compose_letter(f, "ta"), f)["back_translation"]
    assert bt["pass"] and bt["segments"]


def test_back_translation_failure_blocks(monkeypatch):
    from thula.ai import get_ai

    f = FX["kavitha_chain_granted"]
    monkeypatch.setattr(get_ai(), "translate", lambda texts, target, source=None, glossary=None: ["something else"] * len(texts))
    r = audit_letter(compose_letter(f, "ta"), f)
    assert not r["pass"] and not r["back_translation"]["pass"]
    assert any(x["check"] == "back_translation" for x in r["failures"])


def test_back_translation_ignores_punctuation_but_not_omissions(monkeypatch):
    """Seen live: Cloud Translation rendered "LINDULA SINHALA M.V." as "LINDULA SINHALA MV"; that is not a loss."""
    from thula.letters import audit

    class FakeAI:
        def __init__(self, out):
            self.out = out

        def translate(self, texts, target, *, source=None, glossary=None):
            return [self.out] * len(texts)

    seg = {"language": "si", "segments": [{"key": "decision", "text": "x"}]}
    protected = {"decision": {"LINDULA SINHALA M.V."}}
    monkeypatch.setattr(audit, "get_ai", lambda: FakeAI("You will remain on LINDULA SINHALA MV (Nuwara Eliya zone)."))
    assert audit._back_translation(seg, protected)["pass"]
    monkeypatch.setattr(audit, "get_ai", lambda: FakeAI("You will remain on LINDULA SINHALA (Nuwara Eliya zone)."))
    assert audit._back_translation(seg, protected)["missing"] == ["decision:LINDULA SINHALA M.V."]


def test_rephrase_keeps_tokens_and_rejects_lossy_rewrites(monkeypatch):
    from thula.ai import get_ai

    f = FX["kavitha_chain_granted"]
    assert compose_letter(f, "en", rephrase=True).text == compose_letter(f, "en").text  # stub = identity
    monkeypatch.setattr(get_ai(), "generate_json", lambda task, prompt, schema, **kw: {
        "segments": [{"key": "decision", "text": "Good news: you are moving to a new school!"}]})
    letter = compose_letter(f, "en", rephrase=True)
    assert "NEWTON TAMIL V." in letter.text and letter.phrasing == "template"


def test_get_path():
    f = FX["cost_release"]
    assert get_path(f, "why_not_first.teachers_losing_transfer.length") == 2
    assert get_path(f, "preferences[0].school_name") == "SRI SENANANDA M.V."
    with pytest.raises(KeyError):
        get_path(f, "preferences[5].school_name")


def test_translation_glossary_export(tmp_path):
    p = g.export_translation_glossary(tmp_path / "gl.csv")
    lines = p.read_text("utf-8").splitlines()
    assert lines[0] == "en,si,ta" and len(lines) == len(g.terms()) + 1


def test_back_translation_uses_the_configured_glossary(monkeypatch):
    """THULA_GLOSSARY (set by Terraform) must reach Cloud Translation, so official terms stay fixed."""
    from thula import config
    from thula.letters import audit

    seen = {}

    class FakeAI:
        def translate(self, texts, target, *, source=None, glossary=None):
            seen["glossary"], seen["source"] = glossary, source
            return list(texts)

    monkeypatch.setattr(audit, "get_ai", lambda: FakeAI())
    monkeypatch.setenv("THULA_GLOSSARY", "thula-terms")
    config.settings.cache_clear()
    try:
        audit._back_translation({"language": "si", "segments": [{"key": "s1", "text": "x"}]}, {})
    finally:
        monkeypatch.delenv("THULA_GLOSSARY")
        config.settings.cache_clear()
    assert seen == {"glossary": "thula-terms", "source": "si"}


def _rephrase_all(monkeypatch, edit):
    """Make Gemini's phrasing return every segment edited by `edit` (claims kept, so the rewrite is accepted)."""
    import json as _json

    from thula.ai import get_ai
    from thula.letters import compose as c

    def fake(task, prompt, schema, **kw):
        segs = _json.loads(prompt.split(c._MARK, 1)[1])
        return {"segments": [{"key": s["key"], "text": edit(s["key"], s["text"])} for s in segs]}

    monkeypatch.setattr(get_ai(), "generate_json", fake)


def test_sentence_final_full_stop_is_not_part_of_a_name_or_rule_id(monkeypatch):
    """Live evaluation, 9 Dec 2026: "... with AI." and "... rule NTTP2007-3.4vii-no-excess." were flagged."""
    f = FX["blocked_capacity"]
    base = compose_letter(f, "en").to_dict()
    rid = next(c["display"] for s in base["segments"] for c in s["claims"] if c["fact_path"].endswith("rule_id"))
    _rephrase_all(monkeypatch, lambda key, text: text + (f" This follows rule {rid}." if key == "why_not" else "")
                  + (" This letter was drafted with AI." if key == "closing" else ""))
    letter = compose_letter(f, "en", rephrase=True)
    assert letter.phrasing == "gemini" and f"rule {rid}." in letter.text and "with AI." in letter.text
    res = audit_letter(letter, f, back_translate=False)
    assert res["pass"], res["failures"]


def test_phrasing_that_fails_the_audit_falls_back_to_the_template(monkeypatch):
    from thula.letters.service import compose_audited

    f = FX["kavitha_chain_granted"]
    _rephrase_all(monkeypatch, lambda key, text: text + (" Rest assured, your transfer is final." if key == "closing" else ""))
    letter, audit, rejected = compose_audited(f, "en", rephrase=True)
    assert letter.phrasing == "template" and audit["pass"]
    assert rejected and {x["check"] for x in rejected["failures"]} == {"promise"}
    assert compose_audited(f, "en")[2] is None  # no rephrasing asked: nothing to reject


@pytest.mark.parametrize("lang", LANGS)
def test_phrasing_prompt_names_the_promise_words_the_audit_rejects(monkeypatch, lang):
    """9 Dec live run: 4 rephrased letters said 'rest assured' and were rejected. The prompt now names every word
    the Auditor rejects, in English and the letter's language, so the model can avoid them."""
    from thula.ai import get_ai
    from thula.letters.audit import PROMISES

    seen = {}

    def capture(task, prompt, schema, **kw):
        seen["prompt"] = prompt
        return {"segments": []}

    monkeypatch.setattr(get_ai(), "generate_json", capture)
    compose_letter(FX["kavitha_chain_granted"], lang, rephrase=True)
    head = seen["prompt"].split("SEGMENTS_JSON:")[0]
    for w in PROMISES["en"] + PROMISES[lang]:
        assert f'"{w}"' in head, w
    assert "rest assured" in head and "will succeed" in head
