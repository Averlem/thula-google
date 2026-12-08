"""Offline tests for MoE <-> OSM name matching and location fallbacks."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ingest.osm import core, locate, match, normalise, quality, score  # noqa: E402


def m(cn, name, zone="Hatton", division="Ambagamuwa", medium="T"):
    return {"census_no": cn, "name": name, "zone": zone, "division": division, "medium": medium, "type": "Type2"}


def o(oid, name, lat=6.89, lon=80.60):
    return {"osm_id": oid, "name": name, "lat": lat, "lon": lon}


def test_normalise_expands_moe_abbreviations():
    assert normalise("TALAWAKELLE TAMIL M.V.") == "talawakelle tamil maha vidyalaya"
    assert normalise("CP/N/Talawakele T.M.V") == "talawakele tamil maha vidyalaya"
    assert normalise("SAMANELIYA M.M.V.") == "samaneliya madya maha vidyalaya"
    assert normalise("GAMINI MODEL P.S.") == "gamini model primary school"
    assert normalise("N/GLASSUGH TAMIL VITHIYALAYAM") == "glassugh tamil vidyalaya"
    assert normalise("Hadunuwewa Central Collage") == "hadunuwewa central college"
    assert normalise("CP/N/ Thangakelle No-01 Tamil Maha Vidyalayam") == "thangakelle no 1 tamil maha vidyalaya"


def test_core_drops_generic_words():
    assert core(normalise("PUNDULOYA TAMIL M.V.")) == "punduloya"


def test_spelling_variants_match():
    assert score(m("1", "TANGAKELLE.NO 01 TAMIL M.V."), o("a", "CP/N/ Thangakelle No-01 Tamil Maha Vidyalayam")) >= 85


def test_subset_name_and_national_school_not_accepted():
    # "Gamini" is a subset of "Gamini Model"; the OSM feature is a national school (not in the provincial list).
    assert score(m("2", "GAMINI MODEL P.S.", medium="S"), o("b", "Gamini National School")) < 85


def test_medium_conflict_penalised():
    assert score(m("3", "AGARAPATHANA S.M.V.", medium="S"), o("c", "Agarapatana Tamil Maha Vidyalayam")) < 85


def test_far_from_zone_penalised():
    near = score(m("4", "DELL TAMIL V."), o("d", "Dell Tamil Vidyalayam"))
    far = score(m("4", "DELL TAMIL V."), o("d", "Dell Tamil Vidyalayam", lat=7.6, lon=81.2))
    assert far < near


def test_one_to_one_and_fallbacks():
    moe = [m("10", "DELL TAMIL V.", division="D1"), m("11", "DELL TAMIL V. NO 2", division="D1"),
           m("12", "NOWHERE V.", division="D2", zone="Kotmale")]
    osm = [o("x", "Dell Tamil Vidyalayam", 6.90, 80.61)]
    res = match(moe, osm)
    assert list(res["accepted"]) == ["10"]  # the single OSM feature is used once
    geo = locate(moe, res["accepted"])
    assert geo["10"]["source"] == "osm"
    assert geo["11"]["source"] == "division_centroid" and geo["11"]["lat"] == 6.90
    assert geo["12"]["source"] == "zone_centroid"
    q = quality(moe, osm, geo, res["review"])
    assert q["moe_rows"] == 3 and q["by_source"] == {"osm": 1, "division_centroid": 1, "zone_centroid": 1}
    assert q["null_rates"]["name"] == 0.0
