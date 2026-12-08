"""Synthetic generator: determinism across processes and calibration to MoE totals."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from thula.synth import generate, to_instance

REPO = Path(__file__).resolve().parents[2]
CAL = REPO / "data/derived/calibration.json"


@pytest.fixture(scope="module")
def data():
    return generate("Nuwara Eliya", 2026)


def test_same_seed_identical_json_across_processes(tmp_path):
    outs = []
    for i, hashseed in enumerate(("1", "999")):
        out = tmp_path / f"o{i}.json"
        env = dict(os.environ, PYTHONHASHSEED=hashseed)
        subprocess.run([sys.executable, "-m", "thula.synth", "--seed", "7", "--out", str(out)], check=True, env=env,
                       capture_output=True, cwd=REPO)
        outs.append(out.read_bytes())
    assert outs[0] == outs[1]


def test_different_seed_differs(data):
    assert json.dumps(generate("Nuwara Eliya", 2027)["teachers"][:50]) != json.dumps(data["teachers"][:50])


@pytest.mark.skipif(not CAL.exists(), reason="run python -m ingest.moe first")
def test_calibrated_totals(data):
    cal = json.loads(CAL.read_text())
    est = {k: v["value"] for k, v in cal["estimate"].items()}
    assert data["meta"]["calibrated"]
    places = sum(p["required"] for p in data["posts"])
    assert abs(places - est["required_places_provincial"]) / est["required_places_provincial"] < 0.01
    assert abs(len(data["teachers"]) - est["provincial_teachers"]) / est["provincial_teachers"] < 0.03
    students = sum(s["students"] for s in data["schools"])
    assert abs(students - sum(est["provincial_students_by_type"].values())) / students < 0.01
    inst = to_instance(data)
    cnt = inst.initial_count()
    short = sum(max(0, p.required - cnt[p.id]) for p in inst.posts.values())
    assert abs(short / places - est["vacancy_rate"]) < 0.02
    assert len(data["schools"]) == cal["real"]["provincial_schools"]


def test_every_person_is_consistent(data):
    inst = to_instance(data)
    assert all(t.post_id in inst.posts for t in inst.teachers)
    assert all(t.home_area and t.home_area.startswith("HA:") for t in inst.teachers)
    assert all(r.home_area for r in inst.recruits)
    for t in inst.teachers:
        if t.request:
            assert 1 <= len(t.request.preferred_schools) <= 5
            assert all(s in inst.schools for s in t.request.preferred_schools)
    assert data["synthetic"] is True


def test_location_sources_labelled(data):
    src = data["meta"]["location_sources"]
    assert sum(src.values()) == len(data["schools"])
    assert set(src) <= {"osm", "division_centroid", "zone_centroid"}


def test_uncalibrated_fallback_still_works():
    d = generate("Nuwara Eliya", 1, calibrated=False)
    assert not d["meta"]["calibrated"] and d["teachers"] and d["recruits"]
