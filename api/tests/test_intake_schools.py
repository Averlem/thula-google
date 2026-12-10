"""School lookup on REAL Nuwara Eliya names (MoE 2024 list), written the way teachers write them."""

import pytest

from thula.intake.schools import district_schools, normalise, school_lookup

D = "Nuwara Eliya"


def test_normalise_expands_moe_abbreviations():
    assert normalise("IDAMEGAMA M.M.V.") == "IDAMEGAMA MADHYA MAHA VIDYALAYA"
    assert normalise("Walapane Maha Vidyalaya") == normalise("WALAPANE M.V.")
    assert normalise("Kirkoswald No 02 Tamil V.") == "KIRKOSWALD 2 TAMIL VIDYALAYA"


def test_district_list_is_the_real_one():
    refs = district_schools(D)
    assert len(refs) == 543
    assert all(r.id.startswith("S") for r in refs)


@pytest.mark.parametrize("pick", [0, 50, 120, 300, 480])
def test_full_words_find_the_abbreviated_moe_name(pick):
    ref = district_schools(D)[pick]
    spoken = (ref.name.replace("M.M.V.", "Madhya Maha Vidyalaya").replace("M.V.", "Maha Vidyalaya")
              .replace(" V.", " Vidyalaya").title())
    res = school_lookup(spoken, D)
    assert res["candidates"][0]["school_id"] == ref.id
    assert len(res["candidates"]) == 3


def test_typo_still_found_but_nonsense_is_not_confident():
    res = school_lookup("Junior Modl School", D)
    assert res["candidates"][0]["name"] == "JUNIOR MODEL SCHOOL" and res["confident"]
    assert not school_lookup("Some Place Nobody Knows", D)["confident"]
    assert school_lookup("", D) == {"query": "", "candidates": [], "confident": False}


SPOKEN = [(r"\bM\.M\.V\.", "Madhya Maha Vidyalaya"), (r"\bP\.T\.V\.", "Primary Tamil Vidyalaya"),
          (r"\bM\.V\.", "Maha Vidyalaya"), (r"\bP\.V\.", "Primary Vidyalaya"), (r"\bP\.S\.", "Primary School"),
          (r"\bK\.V\.", "Kanishta Vidyalaya"), (r"\bT\.V\.", "Tamil Vidyalaya"), (r"\bV\.$", "Vidyalaya")]


def test_every_school_resolves_from_its_spoken_name():
    """All 543 schools, named in full words as a teacher would say or write them. Found live: "Vidyasekhara Primary
    School" (MoE: VIDYASEKHARA P.S.) lost to P.V. schools, and "M.V., NORWOOD" kept its abbreviation (7 misses)."""
    import re

    wrong, unsure = [], []
    for s in district_schools("Nuwara Eliya"):
        q = s.name
        for rx, rep in SPOKEN:
            q = re.sub(rx, rep, q)
        r = school_lookup(q.title(), "Nuwara Eliya")
        if r["candidates"][0]["school_id"] != s.id:
            wrong.append((q, s.name, r["candidates"][0]["name"]))
        elif not r["confident"]:
            unsure.append(q)
    assert not wrong and not unsure, (wrong[:5], unsure[:5])


def _typo(name: str, rng) -> str:
    words = name.split()
    i = max(range(len(words)), key=lambda j: len(words[j]))
    w = words[i]
    if len(w) < 5:
        return name
    k, op = rng.randrange(1, len(w) - 1), rng.choice(["drop", "swap", "double"])
    words[i] = (w[:k] + w[k + 1:] if op == "drop" else
                w[:k] + w[k + 1] + w[k] + w[k + 2:] if op == "swap" else w[:k] + w[k] + w[k:])
    return " ".join(words)


def test_misspelled_names_are_never_confidently_wrong():
    """The failure that matters: a confident wrong school goes into the draft without the teacher being asked.
    Measured with the stub embedding: 518/543 right and confident, the rest ask the teacher; none confidently wrong."""
    import random
    import re

    rng, right, wrong_confident = random.Random(7), 0, []
    for s in district_schools(D):
        q = s.name
        for rx, rep in SPOKEN:
            q = re.sub(rx, rep, q)
        r = school_lookup(_typo(q, rng).title(), D)
        top = r["candidates"][0]["school_id"]
        right += top == s.id and r["confident"]
        if r["confident"] and top != s.id:
            wrong_confident.append((q, s.name, r["candidates"][0]["name"]))
    assert not wrong_confident, wrong_confident[:5]
    assert right >= 510  # 518 when measured; a drop means the scoring regressed


@pytest.mark.parametrize("said", ["Vidyasekara Primary School", "Vidyashekhara Primary School",
                                  "Vidyasekhara Prathamika Vidyalaya", "VIDYASEKHARA P.S."])
def test_romanised_sinhala_names_resolve(said):
    """How Gemini romanised the Sinhala voice note in data/samples (live, 9 Dec), and close variants."""
    r = school_lookup(said, D)
    assert r["confident"] and r["candidates"][0]["school_id"] == "S5539"


def test_medium_words_still_separate_schools():
    assert school_lookup("Lindula Sinhala Maha Vidyalaya", D)["candidates"][0]["name"] == "LINDULA SINHALA M.V."
    assert school_lookup("Lindula Tamil Vidyalaya", D)["candidates"][0]["name"] == "LINDULA TAMIL VIDYALAYAM"


@pytest.mark.parametrize("suffix", ["ප්‍රාථමික විද්‍යාලය", "ஆரம்பப் பள்ளி"])
def test_original_script_primary_type_in_a_mixed_school_name(suffix):
    result = school_lookup(f"Vidyasekara {suffix}", D)
    assert result["confident"] and result["candidates"][0]["school_id"] == "S5539"
    assert not school_lookup(suffix, D)["confident"]


@pytest.mark.parametrize("suffix", ["මහා විද්‍යාලය", "மகா வித்தியாலயம்"])
def test_original_script_maha_type_in_a_mixed_school_name(suffix):
    assert normalise(f"Walapane {suffix}") == normalise("WALAPANE M.V.")


def test_displaying_one_school_does_not_make_an_ambiguous_query_confident():
    query = "Vidyasekara Vidyalaya"
    result = school_lookup(query, D)
    first = school_lookup(query, D, k=1)
    assert first["candidates"] == result["candidates"][:1]
    assert not result["confident"] and not first["confident"]
    assert school_lookup(query, D, k=0)["candidates"] == []
