"""Rulebook studio routes (orchestrator)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from thula.api.deps import Principal, require
from thula.service import data as data_svc
from thula.service import rulebooks as rb_svc
from thula.store import get_store

router = APIRouter(prefix="/rulebooks")


class Note(BaseModel):
    note: str = ""


@router.get("")
def list_rulebooks(p: Principal = Depends(require("board", "ministry"))) -> list[dict]:
    data_svc.ensure_seeded(get_store())
    return rb_svc.summary(get_store())


@router.get("/{rid}")
def get_rulebook(rid: str, p: Principal = Depends(require("board", "ministry"))) -> dict:
    st = get_store()
    rb = st.get("rulebooks", rid)
    if not rb:
        raise HTTPException(404, "rulebook not found")
    return rb | {"rules": rb_svc.latest(st, rid), "in_force": [d["id"] for d in rb_svc.in_force(st, rid)]}


@router.post("/{rid}/rules")
def add_rules(rid: str, rules: list[dict[str, Any]], p: Principal = Depends(require("board"))) -> dict:
    return {"keys": rb_svc.add_rules(get_store(), rid, rules, p.actor)}


@router.put("/{rid}/rules/{rule_id}")
def edit_rule(rid: str, rule_id: str, rule: dict[str, Any], p: Principal = Depends(require("board"))) -> dict:
    return {"key": rb_svc.edit_rule(get_store(), rid, rule_id, rule, p.actor)}


@router.post("/{rid}/rules/{rule_id}/approve")
def approve(rid: str, rule_id: str, body: Note, p: Principal = Depends(require("board"))) -> dict:
    return rb_svc.approve(get_store(), rid, rule_id, p.actor, body.note)


@router.post("/{rid}/rules/{rule_id}/reject")
def reject(rid: str, rule_id: str, body: Note, p: Principal = Depends(require("board"))) -> dict:
    if not body.note.strip():
        raise HTTPException(422, "a rejection needs a note")
    return rb_svc.reject(get_store(), rid, rule_id, p.actor, body.note)


@router.get("/{rid}/rules/{rule_id}/tests")
def rule_tests(rid: str, rule_id: str, p: Principal = Depends(require("board"))) -> list[dict]:
    return rb_svc.tests_for(get_store(), rid, rule_id)
