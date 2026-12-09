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
