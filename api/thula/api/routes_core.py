"""Core routes (orchestrator): district data, requests, plans, scenarios, public results, admin."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from thula.api.deps import Principal, principal, require
from thula.api.ratelimit import rate_limit
from thula.service import data as data_svc
from thula.service import plans as plan_svc
from thula.service import rulebooks as rb_svc
from thula.store import get_store, now_iso

router = APIRouter()
REASONS = ("medical", "spouse", "hardship_service", "children_schooling", "other")


# ----------------------------------------------------------------- district


@router.get("/district")
def district() -> dict[str, Any]:
    st = get_store()
    inst = data_svc.load_instance(st)
    zones = sorted({s.zone for s in inst.schools.values()})
    counts = inst.initial_count()
    demand = sum(p.required for p in inst.posts.values())
    return {"district": inst.district, "zones": zones, "synthetic_people": True,
            "schools": [{"id": s.id, "name": s.name, "zone": s.zone, "school_class": s.school_class, "lat": s.lat,
                         "lon": s.lon, "students": s.students} for s in inst.schools.values()],
            "totals": {"schools": len(inst.schools), "posts": len(inst.posts), "places": demand,
                       "teachers": len(inst.teachers), "recruits": len(inst.recruits),
                       "vacancies": sum(max(0, p.required - counts[pid]) for pid, p in inst.posts.items())}}


def _school_posts(inst: Any, school_id: str) -> list[dict[str, Any]]:
    counts = inst.initial_count()
    return [{"post_id": pid, "subject": q.subject, "medium": q.medium, "level": q.level, "required": q.required,
             "staffed": counts[pid]} for pid, q in inst.posts.items() if q.school_id == school_id]


@router.get("/schools/{school_id}")
def school(school_id: str, p: Principal = Depends(principal)) -> dict[str, Any]:
    inst = data_svc.load_instance(get_store())
    s = inst.schools.get(school_id)
    if not s:
        raise HTTPException(404, "school not found")
    return {"id": s.id, "name": s.name, "zone": s.zone, "division": s.division, "school_class": s.school_class,
            "lat": s.lat, "lon": s.lon, "students": s.students, "posts": _school_posts(inst, school_id)}


# ----------------------------------------------------------------- staffing confirmation
# Before the board plans, each principal confirms the school's staffing needs (posts by subject, medium and level)
# or flags a problem with a short note. Stored in staffing_confirmations/{school_id}; one current record per school.


class StaffingIn(BaseModel):
    status: Literal["confirmed", "flagged"] = "confirmed"
    note: str = Field(default="", max_length=500)


def _own_school(p: Principal, school_id: str) -> None:
    if p.role == "principal" and p.school_id != school_id:
        raise HTTPException(403, "principals can only act for their own school")


@router.post("/schools/{school_id}/staffing-confirmation")
def confirm_staffing(school_id: str, body: StaffingIn, p: Principal = Depends(require("principal"))) -> dict:
    _own_school(p, school_id)
    st = get_store()
    inst = data_svc.load_instance(st)
    if school_id not in inst.schools:
        raise HTTPException(404, "school not found")
    note = body.note.strip()
    if body.status == "flagged" and not note:
        raise HTTPException(422, "a note is required to flag staffing needs")
    posts = _school_posts(inst, school_id)
    doc = {"school_id": school_id, "status": body.status, "note": note, "by": p.actor, "at": now_iso(),
           # what the principal saw when confirming (subject|medium|level -> required, staffed)
           "posts": [{"post_id": x["post_id"], "required": x["required"], "staffed": x["staffed"]} for x in posts],
           "vacancies": sum(max(0, x["required"] - x["staffed"]) for x in posts)}
    st.put("staffing_confirmations", school_id, doc)
    st.audit(p.actor, f"{body.status}_staffing", f"school:{school_id}", {"note": note, "vacancies": doc["vacancies"]})
    return st.get("staffing_confirmations", school_id) or {}


@router.get("/schools/{school_id}/staffing-confirmation")
def get_staffing_confirmation(school_id: str, p: Principal = Depends(require("principal", "board"))) -> dict:
    _own_school(p, school_id)
    return get_store().get("staffing_confirmations", school_id) or {"school_id": school_id, "status": "pending"}


@router.get("/staffing-confirmations")
def list_staffing_confirmations(p: Principal = Depends(require("board"))) -> list[dict]:
    return sorted(get_store().query("staffing_confirmations"), key=lambda d: d["school_id"])


@router.get("/teachers/{teacher_id}")
def teacher(teacher_id: str, p: Principal = Depends(principal)) -> dict[str, Any]:
    if p.role == "public" or (p.role == "teacher" and p.teacher_id != teacher_id):
        raise HTTPException(403, "teachers can only see their own record")
    st = get_store()
    inst = data_svc.load_instance(st)
    t = inst.teacher_by_id.get(teacher_id)
    if not t:
        raise HTTPException(404, "teacher not found")
    if p.role == "principal" and p.school_id != t.post_id.split("|")[0]:
        raise HTTPException(403, "principals can only see their own school's teachers")
    out = data_svc.teacher_json(t)
    out["request_record"] = st.get("requests", teacher_id)
    return out


# ----------------------------------------------------------------- requests


class RequestIn(BaseModel):
    teacher_id: str
    preferred_schools: list[str] = Field(min_length=1, max_length=5)
    reason: str = "other"
    evidence_ok: bool = False
    source: str = "form"
    language: str = "en"


@router.post("/requests")
def create_request(body: RequestIn, p: Principal = Depends(require("teacher", "principal", "board"))) -> dict:
    st = get_store()
    inst = data_svc.load_instance(st)
    t = inst.teacher_by_id.get(body.teacher_id)
    if not t:
        raise HTTPException(404, "teacher not found")
    if p.role == "teacher" and p.teacher_id != body.teacher_id:
        raise HTTPException(403, "teachers can only apply for themselves")
    if p.role == "principal" and p.school_id != t.post_id.split("|")[0]:
        raise HTTPException(403, "principals can file only for their own school's teachers")
    if body.reason not in REASONS:
        raise HTTPException(422, f"reason must be one of {REASONS}")
    unknown = [s for s in body.preferred_schools if s not in inst.schools]
    if unknown:
        raise HTTPException(422, f"unknown schools: {unknown}")
    prev = st.get("requests", body.teacher_id) or {}
    doc = body.model_dump() | {"status": "submitted", "created_at": now_iso(), "filed_by": p.actor,
                               "years_waited": prev.get("years_waited", 0.0)}
    st.put("requests", body.teacher_id, doc)
    st.audit(p.actor, "submit_request", f"teacher:{body.teacher_id}", {"source": body.source})
    data_svc.bump_version(st)
    return st.get("requests", body.teacher_id) or {}


@router.get("/requests")
def list_requests(status: str | None = None, school_id: str | None = None,
                  p: Principal = Depends(require("principal", "board"))) -> list[dict]:
    st = get_store()
    if p.role == "principal":
        school_id = p.school_id
    rows = [r for r in st.query("requests", [("status", "==", status)] if status else [])
            if not r["id"].startswith("draft-")]  # intake drafts await teacher confirmation
    if school_id:
        inst = data_svc.load_instance(st)
        rows = [r for r in rows if inst.teacher_by_id.get(r["teacher_id"])
                and inst.teacher_by_id[r["teacher_id"]].post_id.startswith(school_id + "|")]
    return rows[:1000]


class Note(BaseModel):
    note: str = ""


@router.post("/requests/{teacher_id}/confirm")
def confirm_request(teacher_id: str, body: Note, p: Principal = Depends(require("principal", "board"))) -> dict:
    st = get_store()
    r = st.get("requests", teacher_id)
    # Only a teacher's own request is confirmed here. An intake draft (requests/draft-<job>) is confirmed by the
    # teacher, field by field, through /intake/jobs/{id}/confirm; an officer confirming it would submit fields the
    # teacher never checked.
    if not r or r.get("status") == "awaiting_teacher_confirmation" or r.get("teacher_id", teacher_id) != teacher_id:
        raise HTTPException(404, "no request for this teacher")
    inst = data_svc.load_instance(st)
    teacher = inst.teacher_by_id.get(teacher_id)
    if teacher is None:
        raise HTTPException(404, "no such teacher")
    if p.role == "principal" and not teacher.post_id.startswith(f"{p.school_id}|"):
        raise HTTPException(403, "not your school")
    st.put("requests", teacher_id, {"status": "confirmed", "confirmed_by": p.actor, "confirmed_at": now_iso(),
                                    "confirm_note": body.note}, merge=True)
    st.audit(p.actor, "confirm_request", f"teacher:{teacher_id}", {"note": body.note})
    data_svc.bump_version(st)
    return st.get("requests", teacher_id) or {}


# ----------------------------------------------------------------- plans


class PlanIn(BaseModel):
    rulebook_id: str = rb_svc.DEFAULT_RULEBOOK
    scenario: dict[str, Any] | None = None
    label: str | None = None


@router.post("/plans", dependencies=[Depends(rate_limit("solve"))])
def create_plan(body: PlanIn, p: Principal = Depends(require("board"))) -> dict:
    plan = plan_svc.create_plan(get_store(), p.actor, body.rulebook_id, body.scenario, body.label)
    return plan_svc.summary_view(plan)


@router.get("/plans")
def list_plans(include_scenarios: bool = False,
               p: Principal = Depends(require("board", "ministry", "principal", "teacher"))) -> list[dict]:
    """District plans, newest first. Sandbox scenarios only on request: they can never be approved."""
    rows = [plan_svc.summary_view(x) for x in get_store().query("plans")
            if include_scenarios or x.get("kind") != "scenario"]
    if p.role in ("teacher", "principal"):
        rows = [r for r in rows if r.get("status") == "approved"]
    return sorted(rows, key=lambda r: r["created_at"], reverse=True)


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str, p: Principal = Depends(require("board", "ministry", "principal", "teacher"))) -> dict:
    plan = plan_svc.get_plan(get_store(), plan_id)
    if p.role in ("teacher", "principal") and plan.get("status") != "approved":
        raise HTTPException(403, "plan not released")
    return plan_svc.summary_view(plan)


@router.get("/plans/{plan_id}/items")
def plan_items(plan_id: str, school_id: str | None = None, person_id: str | None = None, moved: bool | None = None,
               p: Principal = Depends(require("board", "ministry", "principal", "teacher"))) -> list[dict]:
    st = get_store()
    plan = plan_svc.get_plan(st, plan_id)
    if p.role == "teacher":
        if plan.get("status") != "approved":
            raise HTTPException(403, "plan not released")
        person_id = p.teacher_id
    if p.role == "principal":
        if plan.get("status") != "approved":
            raise HTTPException(403, "plan not released")
        school_id = p.school_id
    where: list = [("plan_id", "==", plan_id)]
    if person_id:
        where.append(("person_id", "==", person_id))
    rows = st.query("plan_items", where)
    if school_id:
        rows = [r for r in rows if school_id in (r.get("from_school"), r.get("to_school"))]
    if moved is not None:
        rows = [r for r in rows if r.get("moved") == moved]
    return rows


@router.get("/plans/{plan_id}/chains")
def plan_chains(plan_id: str, min_released: int = 0, limit: int = 500,
                p: Principal = Depends(require("board", "ministry"))) -> list[dict]:
    rows = [c for c in get_store().query("plan_chains", [("plan_id", "==", plan_id)])
            if c["teachers_released"] >= min_released]
    rows.sort(key=lambda c: (-c["teachers_released"], -c["people_placed"], c["chain_id"]))
    return rows[:limit]


@router.get("/plans/{plan_id}/why-not/{teacher_id}")
def why_not(plan_id: str, teacher_id: str, school_id: str | None = None,
            p: Principal = Depends(require("board", "teacher", "principal"))) -> dict:
    if p.role == "teacher" and p.teacher_id != teacher_id:
        raise HTTPException(403, "teachers can only ask about their own case")
    if p.role in ("teacher", "principal"):
        st = get_store()
        plan = st.get("plans", plan_id)
        if plan is None:
            raise HTTPException(404, "plan not found")
        if plan.get("status") != "approved":  # same rule as plan items: drafts are for the board
            raise HTTPException(403, "only approved plans can be queried")
        if p.role == "principal":
            t = data_svc.load_instance(st).teacher_by_id.get(teacher_id)
            if t is None or t.post_id.split("|")[0] != p.school_id:
                raise HTTPException(403, "principals can only ask about their own school's teachers")
    return plan_svc.why_not(get_store(), plan_id, teacher_id, school_id)


class AppealIn(BaseModel):
    teacher_id: str
    school_id: str


@router.post("/plans/{plan_id}/appeals/simulate", dependencies=[Depends(rate_limit("solve"))])
def simulate_appeal(plan_id: str, body: AppealIn, p: Principal = Depends(require("board"))) -> dict:
    out = plan_svc.simulate_appeal(get_store(), plan_id, body.teacher_id, body.school_id)
    get_store().audit(p.actor, "simulate_appeal", f"plan:{plan_id}", body.model_dump())
    return out


@router.post("/plans/{plan_id}/approve")
def approve_plan(plan_id: str, body: Note, p: Principal = Depends(require("board"))) -> dict:
    return plan_svc.summary_view(plan_svc.approve(get_store(), plan_id, p.actor, body.note))


class OverrideIn(BaseModel):
    person_id: str
    post_id: str
    reason: str


@router.post("/plans/{plan_id}/override")
def override(plan_id: str, body: OverrideIn, p: Principal = Depends(require("board"))) -> dict:
    return plan_svc.summary_view(plan_svc.override(get_store(), plan_id, body.person_id, body.post_id, body.reason,
                                                   p.actor))


# ----------------------------------------------------------------- policy lab


class ScenarioIn(BaseModel):
    base_plan_id: str
    label: str = "scenario"
    overrides: dict[str, Any] | None = None
    scenario: dict[str, Any] | None = None


@router.post("/scenarios", dependencies=[Depends(rate_limit("solve"))])
def create_scenario(body: ScenarioIn, p: Principal = Depends(require("ministry", "board"))) -> dict:
    return plan_svc.scenario(get_store(), body.base_plan_id, p.actor, body.label, body.overrides, body.scenario)


@router.get("/scenarios/{scenario_id}")
def get_scenario(scenario_id: str, p: Principal = Depends(require("ministry", "board"))) -> dict:
    s = get_store().get("scenarios", scenario_id)
    if not s:
        raise HTTPException(404, "scenario not found")
    return s


@router.get("/scenarios")
def list_scenarios(p: Principal = Depends(require("ministry", "board"))) -> list[dict]:
    return sorted(get_store().query("scenarios"), key=lambda s: s["created_at"], reverse=True)


# ----------------------------------------------------------------- public + admin


@router.get("/public/results")
def public_results(zone: str | None = None) -> dict:
    return plan_svc.public_results(get_store(), zone)


@router.post("/admin/reset-demo")
def reset_demo(p: Principal = Depends(require("admin"))) -> dict:
    return data_svc.seed_demo(get_store())


@router.get("/audit")
def audit_log(limit: int = 200, p: Principal = Depends(require("board"))) -> list[dict]:
    return get_store().query("audit_log", order_by="at", descending=True, limit=min(limit, 1000))
