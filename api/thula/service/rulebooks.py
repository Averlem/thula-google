"""Versioned rulebooks with human approval.

Storage: `rules/{rulebook_id}:{rule_id}:v{version}` (same keys the Policy Compiler writes) and
`rulebooks/{rulebook_id}` with a monotonically increasing `version` bumped on every approval change.
The rule in force for a rule_id is its highest *approved* version; a newer draft does not displace it until
an officer approves the draft (then the old version becomes `superseded`). Every change is audit-logged.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from thula.rules.rulebook import Policy, compile_policy, run_rule_tests, validate_rule
from thula.store import Store, now_iso

DEFAULT_RULEBOOK = "nttp-2007"


def _key(rid: str, rule_id: str, version: int) -> str:
    return f"{rid}:{rule_id}:v{version}"


def _clean(doc: dict[str, Any]) -> dict[str, Any]:
    """Strip storage-only fields so the rule validates against the schema."""
    allowed = {"rule_id", "kind", "title", "applies_to", "params", "strength", "weight", "source",
               "interpretation_note", "status", "version", "supersedes", "approved_by", "approved_at", "tests"}
    return {k: v for k, v in doc.items() if k in allowed}


def seed_gold(store: Store, rid: str = DEFAULT_RULEBOOK) -> None:
    """Demo seed: the team's gold rules for 20/2007, approved by the demo board officer (labelled as a seed)."""
    from thula.service.data import gold_rules

    docs = {}
    for r in gold_rules():
        r = dict(r, status="approved", approved_by="board-officer-01 (demo seed)", approved_at=now_iso())
        docs[_key(rid, r["rule_id"], r["version"])] = r | {"rulebook_id": rid, "origin": "gold-seed",
                                                           "circular_id": f"nttp-2007-{r['source']['language']}"}
    store.put_many("rules", docs)
    store.put("rulebooks", rid, {"title": "National Teacher Transfer Policy (Circular 20/2007)",
                                 "version": 1, "updated_at": now_iso(), "district_scope": "all"})


def all_versions(store: Store, rid: str) -> list[dict[str, Any]]:
    return store.query("rules", [("rulebook_id", "==", rid)])


def latest(store: Store, rid: str) -> list[dict[str, Any]]:
    """Latest version of every rule_id (what the studio shows)."""
    top: dict[str, dict[str, Any]] = {}
    for d in all_versions(store, rid):
        cur = top.get(d["rule_id"])
        if cur is None or d.get("version", 1) > cur.get("version", 1):
            top[d["rule_id"]] = d
    return sorted(top.values(), key=lambda d: (d.get("source", {}).get("page", 0), d["rule_id"]))


def in_force(store: Store, rid: str) -> list[dict[str, Any]]:
    top: dict[str, dict[str, Any]] = {}
    for d in all_versions(store, rid):
        if d.get("status") != "approved":
            continue
        cur = top.get(d["rule_id"])
        if cur is None or d.get("version", 1) > cur.get("version", 1):
            top[d["rule_id"]] = d
    return sorted(top.values(), key=lambda d: d["rule_id"])


def policy_for(store: Store, rid: str = DEFAULT_RULEBOOK) -> tuple[Policy, dict[str, Any]]:
    rules = in_force(store, rid)
    rb = store.get("rulebooks", rid) or {}
    snapshot = {"rulebook_id": rid, "rulebook_version": rb.get("version", 0),
                "rule_keys": sorted(d["id"] for d in rules)}
    return compile_policy([_clean(d) for d in rules]), snapshot


def policy_from_snapshot(store: Store, snapshot: dict[str, Any]) -> Policy:
    docs = [store.get("rules", k) for k in snapshot.get("rule_keys", [])]
    return compile_policy([_clean(d) for d in docs if d])


def summary(store: Store) -> list[dict[str, Any]]:
    out = []
    for rb in store.query("rulebooks"):
        counts: dict[str, int] = {}
        for d in latest(store, rb["id"]):
            counts[d["status"]] = counts.get(d["status"], 0) + 1
        out.append({"rulebook_id": rb["id"], "title": rb.get("title"), "version": rb.get("version", 0),
                    "counts_by_status": counts})
    return out


def _bump(store: Store, rid: str) -> int:
    rb = store.get("rulebooks", rid) or {"title": rid, "version": 0}
    v = int(rb.get("version", 0)) + 1
    store.put("rulebooks", rid, rb | {"version": v, "updated_at": now_iso()})
    return v


def add_rules(store: Store, rid: str, rules: list[dict[str, Any]], actor: str) -> list[str]:
    errors = {}
    for r in rules:
        if r.get("status") == "approved":
            errors[r.get("rule_id", "?")] = ["new rules enter as draft; approval is a separate officer action"]
            continue
        e = validate_rule(_clean(r))
        if e:
            errors[r.get("rule_id", "?")] = e
    if errors:
        raise HTTPException(422, {"errors": errors})
    keys = []
    for r in rules:
        prev = [d for d in all_versions(store, rid) if d["rule_id"] == r["rule_id"]]
        v = max((d.get("version", 1) for d in prev), default=0) + 1
        doc = _clean(r) | {"version": v, "rulebook_id": rid, "created_at": now_iso(), "created_by": actor}
        circ = r.get("circular_id") or next((d.get("circular_id") for d in sorted(
            prev, key=lambda d: -d.get("version", 1)) if d.get("circular_id")), None)
        if circ:  # storage-only link to the circular the quote comes from (for the page viewer)
            doc["circular_id"] = circ
        if prev:
            doc["supersedes"] = _key(rid, r["rule_id"], v - 1)
        k = _key(rid, r["rule_id"], v)
        store.put("rules", k, doc)
        keys.append(k)
    store.audit(actor, "add_rules", f"rulebook:{rid}", {"keys": keys})
    return keys


def edit_rule(store: Store, rid: str, rule_id: str, rule: dict[str, Any], actor: str) -> str:
    rule = dict(rule, rule_id=rule_id, status="draft")
    rule.pop("approved_by", None)
    rule.pop("approved_at", None)
    return add_rules(store, rid, [rule], actor)[0]


def _latest_doc(store: Store, rid: str, rule_id: str) -> dict[str, Any]:
    docs = [d for d in all_versions(store, rid) if d["rule_id"] == rule_id]
    if not docs:
        raise HTTPException(404, f"rule {rule_id} not found in {rid}")
    return max(docs, key=lambda d: d.get("version", 1))


def approve(store: Store, rid: str, rule_id: str, actor: str, note: str = "") -> dict[str, Any]:
    d = _latest_doc(store, rid, rule_id)
    if d["status"] == "approved":
        return d
    if d["status"] in ("rejected", "superseded"):
        raise HTTPException(409, f"cannot approve a {d['status']} rule; edit it to create a new draft")
    if d["status"] == "needs_interpretation" and not note.strip():
        raise HTTPException(422, "this rule needs interpretation: record the officer's interpretation in the note")
    body = _clean(d) | {"status": "approved", "approved_by": actor, "approved_at": now_iso()}
    errs = validate_rule(body)
    if errs:
        raise HTTPException(422, {"errors": errs})
    tests = run_rule_tests(body)
    if not all(t["pass"] for t in tests):
        raise HTTPException(422, {"failing_rule_tests": tests})
    for old in in_force(store, rid):
        if old["rule_id"] == rule_id and old["id"] != d["id"]:
            store.put("rules", old["id"], {"status": "superseded", "superseded_at": now_iso()}, merge=True)
    store.put("rules", d["id"], {"status": "approved", "approved_by": actor, "approved_at": body["approved_at"],
                                 "approval_note": note}, merge=True)
    v = _bump(store, rid)
    store.audit(actor, "approve_rule", d["id"], {"note": note, "rulebook_version": v})
    return store.get("rules", d["id"]) or {}


def reject(store: Store, rid: str, rule_id: str, actor: str, note: str) -> dict[str, Any]:
    d = _latest_doc(store, rid, rule_id)
    if d["status"] == "approved":
        raise HTTPException(409, "rule is in force; edit it to propose a replacement instead")
    store.put("rules", d["id"], {"status": "rejected", "rejected_by": actor, "rejected_at": now_iso(),
                                 "rejection_note": note}, merge=True)
    v = _bump(store, rid)
    store.audit(actor, "reject_rule", d["id"], {"note": note, "rulebook_version": v})
    return store.get("rules", d["id"]) or {}


def tests_for(store: Store, rid: str, rule_id: str) -> list[dict[str, Any]]:
    return run_rule_tests(_clean(_latest_doc(store, rid, rule_id)))
