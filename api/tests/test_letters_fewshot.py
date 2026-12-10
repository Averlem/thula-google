"""Few-shot translation: examples come from the official circular, candidates are checked, nothing is applied."""

import json
import os

os.environ.setdefault("THULA_MODE", "local")

from thula.ai import get_ai
from thula.letters import fewshot as fs


def test_examples_are_aligned_clauses_of_the_official_issue():
    for lang in ("si", "ta"):
        ex = fs.parallel_examples(lang)
        assert len(ex) >= 5
        for e in ex:
            assert sorted(fs._DIGITS.findall(e["en"])) == sorted(fs._DIGITS.findall(e[lang]))
            assert e[lang] in " ".join(fs._clauses(lang).values())  # verbatim from the Ministry's own text


def test_required_terms_are_only_those_the_official_issue_uses():
    att = fs.attested_terms("si")
    official = " ".join(fs._clauses("si").values())
    assert att and all(v in official for v in att.values())
    assert not set(att) & set(fs.suggested_terms("si"))


def test_prompt_carries_examples_terms_and_strings():
    system, prompt = fs.build_prompt({"appeal": "You may appeal within {days} days."}, "si", context="letters")
    assert "official" in system and "{school}" in system
    assert fs.parallel_examples("si")[0]["si"] in prompt
    data = json.loads(prompt.split(fs._MARK, 1)[1])
    assert data == [{"key": "appeal", "en": "You may appeal within {days} days."}]


def test_checks_catch_lost_placeholders_numbers_and_terms():
    en = "If you disagree, appeal within {days} days to the Appeal Board."
    assert "placeholders changed" in fs.check(en, "අභියාචනා මණ්ඩලයට දින තුළ", "si")[0]
    good = "එකඟ නොවේ නම් දින {days} ඇතුළත අභියාචනා මණ්ඩලයට අභියාචනයක් ඉදිරිපත් කරන්න."
    assert fs.check(en, good, "si") == []  # an inflected form of a required term counts
    assert any("required term" in p for p in fs.check(en, "දින {days} ඇතුළත ඉදිරිපත් කරන්න.", "si"))
    assert fs.check("Within 15 days", "දින 16 ඇතුළත", "si") == ["numbers differ from the English"]
    assert fs.check("x", "  ", "si") == ["empty"]


def test_translate_returns_candidates_for_review_and_never_applies(monkeypatch):
    monkeypatch.setattr(get_ai(), "generate_json", lambda task, prompt, schema, **kw: {"items": [
        {"key": "closing", "text": "මෙය {x} නොවේ"}]})
    res = fs.translate({"closing": "The Transfer Board made this decision."}, "si", context="letters",
                       current={"closing": "old"})
    row = res["items"][0]
    assert row["current"] == "old" and row["review"] == "needs_native_review" and row["problems"]
    assert res["with_problems"] == 1


def test_sources_read_letters_and_web_strings():
    en, si = fs.letter_strings("si")
    assert set(en) == set(si) and "{new_school}" in en["granted"]
    wen, wsi = fs.web_strings("si")
    assert len(wen) > 100 and wen["app_name"] == "Thula" and set(wen) <= set(wsi) | set(wen)


def test_cli_stub_run(tmp_path):
    out = tmp_path / "c.json"
    fs.main(["--target", "letters", "--lang", "si", "--keys", "granted", "closing", "--out", str(out)])
    res = json.loads(out.read_text("utf-8"))
    assert res["mode"] == "stub" and res["warning"] and len(res["items"]) == 2


def test_everyday_register_uses_app_wording_not_the_circular():
    from thula.letters import fewshot as f

    system, prompt = f.build_prompt({"send": "Send"}, "si", context="app", register="everyday")
    assert "formal" in system and "circular" in system  # told to avoid the circular's register
    assert "20/2007" not in prompt
    ex = f.everyday_examples("si", {"send"})
    assert ex and all(e["key"] != "send" for e in ex) and len(ex) <= f.EVERYDAY_N
    assert all(e["si"] != e["en"] for e in ex)
    res = f.translate({"send": "Send"}, "si", context="app", register="everyday")
    assert res["register"] == "everyday" and res["items"][0]["review"] == "needs_native_review"


def test_naturalness_rank_orders_by_loss_and_reads_fewshot_output(tmp_path):
    import json

    from thula.letters import naturalness as n

    fake = lambda texts: [len(t) * 0.1 if "stiff" in t else 0.5 for t in texts]
    ranked = n.rank({"k": ["very stiff wording", "plain", "plain", ""]}, fake)
    assert [r["text"] for r in ranked["k"]] == ["plain", "very stiff wording"]  # duplicates and blanks dropped
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"items": [{"key": "a", "current": "x", "candidate": "y"}]}), "utf-8")
    assert n.load_candidates(p) == {"a": ["x", "y"]}
