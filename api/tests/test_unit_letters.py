"""Decision-letter claim provenance, audit diagnostics and release boundaries in stub mode."""

import io
import wave

import pytest

from thula.ai import get_ai
from thula.letters import glossary, service
from thula.letters.audit import PROMISES, audit_letter
from thula.letters.compose import compose_letter
from thula.letters.fixtures import fixtures
from thula.store import MemoryStore


LANGUAGES = ("en", "si", "ta")


def segment(letter, key):
    return next(s for s in letter.segments if s.key == key)


def claims(seg):
    """Index claims by source path and verify that each display reaches the reader."""
    for claim in seg.claims:
        assert claim.display in seg.text
    return {c.fact_path: c.value for c in seg.claims}


@pytest.mark.parametrize("lang", LANGUAGES)
def test_grant_and_chain_claims(lang):
    """The granted rank, chain length, position and release count have distinct fact paths."""
    facts = fixtures()["kavitha_chain_granted"]
    facts["chain"].update(length=7, position=3, teachers_released=5)
    letter = compose_letter(facts, lang)
    assert claims(segment(letter, "decision")) == {
        "new_school.name": facts["new_school"]["name"],
        "new_school.zone": facts["new_school"]["zone"],
        "granted_rank": 1,
    }
    assert claims(segment(letter, "chain")) == {
        "chain.length": 7, "chain.position": 3, "chain.teachers_released": 5,
    }
    assert "why_not" not in [s.key for s in letter.segments]


@pytest.mark.parametrize("lang", LANGUAGES)
def test_recruit_placement_labels_keep_source_codes(lang):
    """A placed recruit sees local subject and medium labels backed by the original codes."""
    facts = fixtures()["recruit_placed"]
    seg = segment(compose_letter(facts, lang), "decision")
    assert claims(seg) == {
        "new_school.name": facts["new_school"]["name"], "new_school.zone": facts["new_school"]["zone"],
        "subject": facts["subject"], "medium": facts["medium"],
    }
    displays = {c.fact_path: c.display for c in seg.claims}
    assert displays["subject"] == glossary.term("subject_" + facts["subject"], lang)
    assert displays["medium"] == glossary.term("medium_" + facts["medium"], lang)


@pytest.mark.parametrize("lang", LANGUAGES)
def test_rule_explanation_targets_the_ranked_preference(lang):
    """Rule exclusions cite the ranked school even when preferences arrive in a different order."""
    facts = fixtures()["ruled_out_min_service"]
    facts["preferences"].reverse()
    why = facts["why_not_first"]
    seg = segment(compose_letter(facts, lang), "why_not")
    expected = {
        "preferences[1].school_name": facts["preferences"][1]["school_name"],
        "why_not_first.rule_id": why["rule_id"], "why_not_first.rank": 1,
    }
    if lang == "en":
        expected["why_not_first.reason"] = why["reason"]
    else:
        assert why["reason"] not in seg.text
    assert claims(seg) == expected


@pytest.mark.parametrize("lang", LANGUAGES)
def test_capacity_explanation_resolves_missing_rank_by_school(lang):
    """Capacity decisions can recover the preference rank from its school ID."""
    facts = fixtures()["blocked_capacity"]
    facts["why_not_first"].pop("rank")
    letter = compose_letter(facts, lang)
    why = segment(letter, "why_not")
    assert claims(why) == {
        "preferences[0].school_name": facts["preferences"][0]["school_name"],
        "preferences[0].rank": 1, "why_not_first.rule_id": facts["why_not_first"]["rule_id"],
    }
    excess = {"en": "excess of teachers", "si": "අතිරික්ත ගුරුවරුන්", "ta": "மேலதிக ஆசிரியர்கள்"}
    assert excess[lang] in why.text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_classroom_cost_identifies_each_affected_post(lang):
    """Each newly empty classroom contributes its own school, subject, medium and place count."""
    facts = fixtures()["cost_newly_empty"]
    posts = facts["why_not_first"]["newly_empty_posts"]
    destination = facts["new_school"]
    posts.append({
        "school_id": destination["id"], "school": destination["name"], "subject": "science",
        "medium": "ta", "places": 3, "level": "secondary", "post_id": destination["id"] + "|science|ta|secondary",
    })
    why = segment(compose_letter(facts, lang), "why_not")
    values = claims(why)
    for index, post in enumerate(posts):
        for field in ("subject", "medium", "school", "places"):
            assert values[f"why_not_first.newly_empty_posts[{index}].{field}"] == post[field]
        assert glossary.subject_label(post["subject"], lang) in why.text
        assert glossary.medium_label(post["medium"], lang) in why.text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_release_cost_reports_count_without_identifying_other_teachers(lang):
    """The transfer cost exposes the number of affected teachers while keeping their IDs private."""
    facts = fixtures()["cost_release"]
    affected = ["T-FABLE", "T-EMBER", "T-HAZEL", "T-CORAL"]
    facts["why_not_first"]["teachers_losing_transfer"] = affected
    letter = compose_letter(facts, lang)
    why = segment(letter, "why_not")
    assert claims(why)["why_not_first.teachers_losing_transfer.length"] == len(affected)
    assert str(len(affected)) in why.text
    assert all(pid not in letter.text for pid in affected)


@pytest.mark.parametrize(("lang", "journey"), [
    ("en", "longer journeys"), ("si", "දිගු ගමන්"), ("ta", "நீண்ட பயணமோ"),
])
def test_preference_and_journey_cost(lang, journey):
    """The respect-people stage explains worse preferences or journeys for an allowed choice."""
    facts = fixtures()["cost_release"]
    facts["why_not_first"].update(first_worse_stage="respect_people", teachers_losing_transfer=[])
    letter = compose_letter(facts, lang)
    why = segment(letter, "why_not")
    assert journey in why.text
    assert claims(why) == {"why_not_first.rank": 1, "preferences[0].school_name": facts["preferences"][0]["school_name"]}
    assert audit_letter(letter, facts)["pass"]


def checks(letter, facts):
    result = audit_letter(letter, facts, back_translate=False)
    assert result["pass"] is False
    return {(f["segment"], f["check"]) for f in result["failures"]}


def test_wrong_school_from_the_same_plan():
    """Even a known school cannot replace the destination shown by the decision claim."""
    facts = fixtures()["kavitha_chain_granted"]
    letter = compose_letter(facts, "en")
    decision = segment(letter, "decision")
    decision.text = decision.text.replace(facts["new_school"]["name"], facts["current_school"]["name"])
    assert ("decision", "claim_display") in checks(letter, facts)


def test_number_from_a_different_segment():
    """A valid appeal deadline cannot supply an unclaimed number to the closing segment."""
    facts = fixtures()["stay_no_request"]
    letter = compose_letter(facts, "en")
    segment(letter, "closing").text += f" The board meets every {facts['appeal']['deadline_days']} days."
    assert ("closing", "number") in checks(letter, facts)


@pytest.mark.xfail(strict=True, reason="BUG: the Auditor joins a sentence-final school to the next sentence's initial")
def test_sentence_after_school_name():
    """Starting a new sentence after a school name must not create an invented school."""
    facts = fixtures()["blocked_capacity"]
    letter = compose_letter(facts, "en")
    why = segment(letter, "why_not")
    school = facts["preferences"][0]["school_name"]
    why.text += f" The school is {school}. This is your first preference."
    result = audit_letter(letter, facts, back_translate=False)
    assert result["pass"], result["failures"]


def test_additional_school_and_rule_at_sentence_end():
    """Valid sentence-final references pass and unsupported additions fail their respective checks."""
    facts = fixtures()["blocked_capacity"]
    letter = compose_letter(facts, "en")
    why = segment(letter, "why_not")
    school = facts["preferences"][0]["school_name"]
    rid = facts["why_not_first"]["rule_id"]
    original = why.text + f" This follows rule {rid}. The school is {school}."
    why.text = original
    assert audit_letter(letter, facts, back_translate=False)["pass"]
    why.text = f"An alternative is SAGALAPURA SCHOOL; the preferred school is {school}. This follows rule {rid}."
    assert ("why_not", "name") in checks(letter, facts)
    why.text = f"This also follows {rid}-extended. " + original
    assert ("why_not", "rule_id") in checks(letter, facts)


def test_verbatim_quote_tied_to_the_corresponding_rule():
    """Another deciding rule's genuine quote cannot stand in for the cited rule's own quote."""
    facts = fixtures()["kavitha_chain_granted"]
    letter = compose_letter(facts, "ta")
    seg = segment(letter, "rule_1")
    quote = next(c for c in seg.claims if c.fact_path.endswith(".quote"))
    other = facts["deciding_rules"][0]["quote"]
    seg.text = seg.text.replace(quote.display, other)
    quote.display = other
    assert ("rule_1", "quote") in checks(letter, facts)


def test_tampered_medium_claim_with_unchanged_label():
    """A translated label that reads correctly cannot hide a forged underlying medium code."""
    facts = fixtures()["recruit_placed"]
    letter = compose_letter(facts, "si")
    medium = next(c for c in segment(letter, "decision").claims if c.fact_path == "medium")
    medium.value = "en"
    assert ("decision", "claim") in checks(letter, facts)


@pytest.mark.parametrize("lang", LANGUAGES)
def test_each_banned_phrase_is_rejected_in_its_segment(lang):
    """Each listed promise independently fails the audit in the segment where it appears."""
    facts = fixtures()["stay_no_request"]
    letter = compose_letter(facts, lang)
    closing = segment(letter, "closing")
    template = closing.text
    for phrase in PROMISES[lang]:
        closing.text = f"{template} {phrase.upper()}."
        assert ("closing", "promise") in checks(letter, facts), phrase


@pytest.mark.parametrize(("translated_days", "should_pass"), [
    ("14", True),
    ("41", False),
    ("114", False),
])
def test_back_translation_preserves_whole_deadline(monkeypatch, translated_days, should_pass):
    """Punctuation in a school abbreviation can vary while the numerical deadline must match exactly."""
    facts = fixtures()["recruit_placed"]
    letter = compose_letter(facts, "ta")
    source = compose_letter(facts, "en")

    def translate(texts, target, *, source=None, glossary=None):
        assert target == "en" and source == "ta"
        return translated

    translated = [s.text.replace("M.V.", "MV") for s in source.segments]
    appeal_index = next(i for i, s in enumerate(source.segments) if s.key == "appeal")
    translated[appeal_index] = translated[appeal_index].replace("14 days", f"{translated_days} days")
    monkeypatch.setattr(get_ai(), "translate", translate)
    result = audit_letter(letter, facts)
    assert result["pass"] is should_pass
    assert result["back_translation"]["missing"] == ([] if should_pass else ["appeal:14"])


def test_compose_audited_keeps_only_complete_segment_rewrites(monkeypatch):
    """A faithful rewrite survives the audit while a rewrite missing its destination uses the original segment."""
    facts = fixtures()["recruit_placed"]
    template = compose_letter(facts, "en")
    closing = "The Transfer Board made this decision with support from Thula."
    monkeypatch.setattr(get_ai(), "generate_json", lambda *args: {"segments": [
        {"key": "closing", "text": closing}, {"key": "decision", "text": "Your appointment is confirmed."},
    ]})
    letter, audit, rejected = service.compose_audited(facts, "en", rephrase=True)
    assert letter.phrasing == "gemini" and audit["pass"] and rejected is None
    assert segment(letter, "closing").text == closing
    assert segment(letter, "decision") == segment(template, "decision")


def test_release_uses_fallback_audit_for_each_language(monkeypatch):
    """An approved plan releases the audited English fallback while a failed Tamil back-check blocks release."""
    facts = fixtures()["stay_no_request"]
    plan, pid = facts["plan_id"], facts["person_id"]
    store = MemoryStore()
    monkeypatch.setattr(service, "get_store", lambda: store)
    store.put("plans", plan, {"status": "approved"})
    monkeypatch.setattr(get_ai(), "generate_json", lambda *args: {"segments": [
        {"key": "closing", "text": "We guarantee your appeal will succeed."},
    ]})

    def unavailable(*args, **kwargs):
        raise RuntimeError("offline translator unavailable")

    monkeypatch.setattr(get_ai(), "translate", unavailable)
    service.generate(plan, [pid], ["en", "ta"], facts_fn=lambda *_: facts, rephrase=True)
    for lang in ("en", "ta"):
        doc = service.get_letter(plan, pid, lang)
        assert doc["phrasing"] == "template"
        assert doc["text"] == compose_letter(facts, lang).text
        assert any(f["check"] == "promise" for f in doc["phrasing_rejected"]["failures"])
    assert service.release(plan, "demo-board") == {"plan_id": plan, "released": 1, "blocked_by_audit": 1}
    english = service.get_letter(plan, pid, "en")
    tamil = service.get_letter(plan, pid, "ta")
    assert english["audit"]["pass"] and english["status"] == "released" and english["released_at"]
    assert tamil["audit"]["pass"] is False and tamil["status"] == "audit_failed" and tamil["released_at"] is None
    assert {f["check"] for f in tamil["audit"]["failures"]} == {"back_translation"}


def test_read_aloud_reuses_only_identical_text_and_language(monkeypatch, tmp_path):
    """Stub read-aloud yields a playable WAV and synthesizes again after either text or language changes."""
    monkeypatch.setattr(service, "_AUDIO_DIR_OVERRIDE", tmp_path)
    ai = get_ai()
    assert not ai.live
    tts = ai.tts
    calls = []

    def record(text, lang):
        calls.append((text, lang))
        return tts(text, lang)

    monkeypatch.setattr(ai, "tts", record)
    name = fixtures()["blocked_capacity"]["preferences"][0]["school_name"]
    inputs = [(name, "si"), (name, "si"), (name, "ta"), (name + ".", "ta")]
    for text, lang in inputs:
        data, mime = service.audio({"text": text, "language": lang})
        assert mime == "audio/wav"
        with wave.open(io.BytesIO(data)) as reader:
            assert reader.getnframes() > 0
            assert len(reader.readframes(reader.getnframes())) == reader.getnframes() * reader.getsampwidth() * reader.getnchannels()
    assert calls == [inputs[0], inputs[2], inputs[3]]


def test_glossary_exact_phrase_and_unlisted_codes():
    """Official phrases require an exact match and unknown subject or medium codes stay readable."""
    assert glossary.phrase_for_english("Transfer Board", "ta") == glossary.term("transfer_board", "ta")
    assert glossary.phrase_for_english("Transfer Board annex", "ta") is None
    assert glossary.subject_label("field_studies", "si") == "field studies"
    assert glossary.medium_label("zz", "si") == "zz"
    with pytest.raises(KeyError, match="unknown_board"):
        glossary.term("unknown_board", "si")
