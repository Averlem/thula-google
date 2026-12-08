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
