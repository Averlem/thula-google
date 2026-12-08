"""Routes budget guard and MoE calibration figures (read from the downloaded 2024 tables)."""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from ingest.routes import BudgetExceeded, guard, needed_pairs  # noqa: E402


def test_route_pairs_respect_radius_and_cache():
    origins = {"HA:a": (6.97, 80.77)}
    dests = {"near": (6.98, 80.78), "far": (7.9, 81.7), "cached": (6.97, 80.78)}
    assert needed_pairs(origins, dests, {"HA:a|cached": 1.2}) == [("HA:a", "near")]


def test_budget_guard_refuses_large_runs():
    guard([("a", str(i)) for i in range(10_000)])
    with pytest.raises(BudgetExceeded):
        guard([("a", str(i)) for i in range(10_001)])


@pytest.mark.skipif(not (REPO / "data/raw/moe2024/Tbl20240206.xlsx").exists(), reason="MoE tables not downloaded")
def test_calibration_matches_moe_tables():
    from ingest.moe import build_calibration

    cal = build_calibration("Nuwara Eliya")
    r = cal["real"]
    assert (r["schools_total"], r["students_total"], r["teachers_total"]) == (551, 146564, 9532)
    assert (r["national_schools"], r["provincial_schools"]) == (8, 543)
    assert r["students_by_medium"] == {"si": 56785, "ta": 87301, "bilingual": 2202}
    assert sum(r["schools_by_type"].values()) == 551
    e = {k: v["value"] for k, v in cal["estimate"].items()}
    assert sum(e["teachers_by_type"].values()) == pytest.approx(9532, abs=3)
    assert 0.15 < e["vacancy_rate"] < 0.20
    assert e["provincial_teachers"] < 9532
