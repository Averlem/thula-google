"""End-to-end API tests on a tiny district (the Figure 1 chain + a ruled-out teacher)."""

import pytest
from fastapi.testclient import TestClient

from thula.api.app import app
from thula.service import data as data_svc
from thula.store import MemoryStore, set_store

ALM = ["al_maths", "ta", "al"]
SCI = ["science", "ta", "secondary"]


def school(i, cls, zone, lat, lon):
    return {"id": i, "name": f"School {i}", "zone": zone, "school_class": cls, "lat": lat, "lon": lon,
            "scope": "provincial", "division": "", "students": 400}


def post(s, subj, req=1):
    return {"school_id": s, "subject": subj[0], "medium": subj[1], "level": subj[2], "required": req,
            "students_served": 120}


def teacher(i, post_id, yrs, home, request=None, age=40):
    return {"id": i, "post_id": post_id, "years_at_station": yrs, "home": list(home), "age": age, "pregnant": False,
            "hardship_years": {}, "service_years": yrs + 3, "request": request, "home_area": None,
            "audit": {"gender": "f", "ethnicity": "tamil"}}


TINY = {
    "district": "Test", "seed": 1,
    "schools": [school("A", "very_difficult", "Hatton", 6.80, 80.55), school("B", "popular", "Nuwara Eliya", 6.97, 80.77),
                school("C", "popular", "Nuwara Eliya", 6.95, 80.79)],
    "posts": [post("A", ALM), post("B", ALM), post("C", ALM), post("A", SCI), post("B", SCI)],
    "teachers": [
        teacher("kavitha", "A|al_maths|ta|al", 11, (6.975, 80.775),
                {"preferred_schools": ["B"], "reason": "spouse", "evidence_ok": True, "years_waited": 6}),
        teacher("suresh", "B|al_maths|ta|al", 9, (6.951, 80.791),
                {"preferred_schools": ["C"], "reason": "other", "evidence_ok": True, "years_waited": 9}),
        teacher("nimal", "A|science|ta|secondary", 2, (6.97, 80.77),
                {"preferred_schools": ["B"], "reason": "other", "evidence_ok": True, "years_waited": 1}),
        teacher("old", "B|science|ta|secondary", 20, (6.97, 80.77), None, age=57),
    ],
    "recruits": [{"id": "R1", "subject": "al_maths", "medium": "ta", "level": "al", "home": [6.9, 80.7],
                  "merit": 70.0, "home_area": None, "audit": {}}],
}

BOARD = {"X-Demo-Role": "board", "X-Demo-User": "officer1"}


@pytest.fixture()
def client():
    st = MemoryStore()
    set_store(st)
    data_svc.seed_demo(st, data=TINY)
    return TestClient(app)


def test_public_cannot_plan(client):
    assert client.post("/plans", json={}).status_code == 403
    assert client.get("/rulebooks", headers={"X-Demo-Role": "teacher"}).status_code == 403


def test_plan_chain_whynot_letters_facts(client):
    r = client.post("/plans", json={"label": "t"}, headers=BOARD)
    assert r.status_code == 200, r.text
    plan = r.json()
    pid = plan["plan_id"]
    assert plan["counts"]["granted"] == 2 and plan["counts"]["chains_releasing"] == 1
    assert plan["metrics"]["baseline"]["granted"] == 0 and plan["metrics"]["thula"]["vacancies"] == 0
    assert all(s["optimal"] for s in plan["stages"])

    chains = client.get(f"/plans/{pid}/chains?min_released=1", headers=BOARD).json()
    assert [l["person_id"] for l in chains[0]["links"]] == ["R1", "kavitha", "suresh"]

    wn = client.get(f"/plans/{pid}/why-not/nimal", headers=BOARD).json()
    assert wn["answer"] == "ruled_out" and wn["rule_id"] == "NTTP2007-3.2-min-service-difficult"

    from thula.service.plans import letter_facts
    from thula.store import get_store
    f = letter_facts(get_store(), pid, "kavitha")
    assert f["outcome"] == "granted" and f["new_school"]["id"] == "B" and f["granted_rank"] == 1
    assert f["chain"] == {"chain_id": chains[0]["chain_id"], "position": 2, "length": 3, "teachers_released": 2}
    assert f["preferences"][0]["school_name"] == "School B"
    assert {d["rule_id"] for d in f["deciding_rules"]} >= {"NTTP2007-3.2-min-service-difficult"}
    assert all(d["quote"] for d in f["deciding_rules"])
    g = letter_facts(get_store(), pid, "nimal")
    assert g["outcome"] == "not_granted" and g["why_not_first"]["answer"] == "ruled_out"
    assert g["deciding_rules"][0]["rule_id"] == "NTTP2007-3.2-min-service-difficult"
    r1 = letter_facts(get_store(), pid, "R1")
    assert r1["outcome"] == "placed_recruit" and r1["new_school"]["id"] == "A"


def test_teacher_sees_only_released_own_items(client):
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    t = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    assert client.get(f"/plans/{pid}/items", headers=t).status_code == 403
    assert client.post(f"/plans/{pid}/approve", json={"note": "ok"}, headers=BOARD).json()["status"] == "approved"
    items = client.get(f"/plans/{pid}/items?person_id=suresh", headers=t).json()
    assert [i["person_id"] for i in items] == ["kavitha"]
    assert client.get("/teachers/suresh", headers=t).status_code == 403
    assert "audit" not in client.get("/teachers/kavitha", headers=t).json()


def test_scenario_and_public_and_audit(client):
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    m = {"X-Demo-Role": "ministry"}
    sc = client.post("/scenarios", json={"base_plan_id": pid, "label": "tight distance",
                                         "overrides": {"distance_max_km": 0.1}}, headers=m).json()
    granted = next(c for c in sc["comparison"] if c["metric"] == "granted")
    assert granted["base"] == 2 and granted["scenario"] == 0 and granted["delta"] == -2
    assert client.post(f"/plans/{sc['plan_id']}/approve", json={}, headers=BOARD).status_code == 409
    listed = [r["plan_id"] for r in client.get("/plans", headers=BOARD).json()]
    assert pid in listed and sc["plan_id"] not in listed  # sandbox scenarios never appear as district plans
    assert sc["plan_id"] in [r["plan_id"] for r in client.get("/plans?include_scenarios=true", headers=BOARD).json()]
    assert client.get("/public/results").json()["plan_id"] is None  # nothing approved yet: nothing public
    client.post(f"/plans/{pid}/approve", json={"note": "ok"}, headers=BOARD)
    pub = client.get("/public/results").json()
    assert pub["plan_id"] == pid and "kavitha" not in str(pub)
    actions = [a["action"] for a in client.get("/audit", headers=BOARD).json()]
    assert {"create_plan", "create_scenario", "seed_demo"} <= set(actions)


def test_rulebook_approval_flow(client):
    rid = "nttp-2007"
    rb = client.get(f"/rulebooks/{rid}", headers=BOARD).json()
    assert len(rb["in_force"]) == 14
    rule = next(r for r in rb["rules"] if r["rule_id"] == "NTTP2007-3.2-min-service-difficult")
    edited = {k: v for k, v in rule.items() if k not in ("id", "rulebook_id", "origin", "approved_by", "approved_at")}
    edited["params"] = {"years": 2}
    k = client.put(f"/rulebooks/{rid}/rules/{rule['rule_id']}", json=edited, headers=BOARD).json()["key"]
    assert k.endswith(":v2")
    v2 = next(r for r in client.get(f"/rulebooks/{rid}", headers=BOARD).json()["rules"] if r["rule_id"] == rule["rule_id"])
    assert rule["circular_id"] == v2["circular_id"] == "nttp-2007-en"  # page-viewer link survives edits
    # draft does not displace the rule in force until approved
    assert f"{rid}:{rule['rule_id']}:v1" in client.get(f"/rulebooks/{rid}", headers=BOARD).json()["in_force"]
    r = client.post(f"/rulebooks/{rid}/rules/{rule['rule_id']}/approve", json={"note": "board decision"}, headers=BOARD)
    # Lowering the minimum to 2 years breaks the rule's own embedded test ("2 years in a difficult school ->
    # blocked"), so approval is refused until the officer also updates the tests.
    assert r.status_code == 422 and "failing_rule_tests" in r.text


PRINCIPAL_A = {"X-Demo-Role": "principal", "X-Demo-School": "A", "X-Demo-User": "head-a"}


def test_principal_confirms_own_school_staffing(client):
    assert client.get("/schools/A/staffing-confirmation", headers=PRINCIPAL_A).json()["status"] == "pending"
    r = client.post("/schools/A/staffing-confirmation", json={"status": "confirmed"}, headers=PRINCIPAL_A)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["status"] == "confirmed" and doc["by"] == "principal:head-a" and doc["at"]
    assert {x["post_id"] for x in doc["posts"]} == {"A|al_maths|ta|al", "A|science|ta|secondary"}
    assert client.get("/schools/A/staffing-confirmation", headers=PRINCIPAL_A).json()["status"] == "confirmed"
    # flag with a note replaces the record; a flag without a note is refused
    assert client.post("/schools/A/staffing-confirmation", json={"status": "flagged"},
                       headers=PRINCIPAL_A).status_code == 422
    r = client.post("/schools/A/staffing-confirmation", json={"status": "flagged", "note": "science post vacant"},
                    headers=PRINCIPAL_A)
    assert r.status_code == 200 and r.json()["note"] == "science post vacant"
    log = [e for e in client.get("/audit", headers=BOARD).json() if e["target"] == "school:A"]
    assert sorted(e["action"] for e in log) == ["confirmed_staffing", "flagged_staffing"]
    assert {e["actor"] for e in log} == {"principal:head-a"}


def test_principal_cannot_confirm_other_school_staffing(client):
    r = client.post("/schools/B/staffing-confirmation", json={"status": "confirmed"}, headers=PRINCIPAL_A)
    assert r.status_code == 403
    assert client.get("/schools/B/staffing-confirmation", headers=PRINCIPAL_A).status_code == 403
    assert client.get("/staffing-confirmations", headers=PRINCIPAL_A).status_code == 403


def test_teacher_and_public_cannot_confirm_staffing(client):
    t = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    assert client.post("/schools/A/staffing-confirmation", json={}, headers=t).status_code == 403
    assert client.get("/schools/A/staffing-confirmation", headers=t).status_code == 403
    assert client.post("/schools/A/staffing-confirmation", json={}).status_code == 403
    assert client.get("/staffing-confirmations").status_code == 403


def test_board_reads_staffing_confirmations(client):
    client.post("/schools/A/staffing-confirmation", json={"status": "confirmed", "note": "ok"}, headers=PRINCIPAL_A)
    rows = client.get("/staffing-confirmations", headers=BOARD).json()
    assert [(x["school_id"], x["status"]) for x in rows] == [("A", "confirmed")]
    assert client.get("/schools/A/staffing-confirmation", headers=BOARD).json()["note"] == "ok"
    assert client.get("/schools/B/staffing-confirmation", headers=BOARD).json()["status"] == "pending"
    # the board reads but does not confirm on a principal's behalf
    assert client.post("/schools/B/staffing-confirmation", json={}, headers=BOARD).status_code == 403


def test_overrides_reach_analytics_and_why_not(client):
    """A board override replaces the solver's choice in the analytics bundle and is reported by why-not."""
    from thula.service import plans as plan_svc

    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    items = client.get(f"/plans/{pid}/items", headers=BOARD).json()
    it = next(i for i in items if i.get("from_post") and i.get("to_post") and i["from_post"] != i["to_post"])
    r = client.post(f"/plans/{pid}/override", headers=BOARD,
                    json={"person_id": it["person_id"], "post_id": it["from_post"], "reason": "test: keep in place"})
    assert r.status_code == 200
    bundle = plan_svc.plan_bundle(pid)
    assert bundle.assignment[it["person_id"]] == it["from_post"] and it["person_id"] not in bundle.granted
    w = client.get(f"/plans/{pid}/why-not/{it['person_id']}", headers=BOARD).json()
    assert w["board_override"]["to"] == it["from_post"] and w["board_override"]["reason"] == "test: keep in place"
