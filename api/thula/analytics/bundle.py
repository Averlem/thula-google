"""What analytics needs from a plan, and how routes obtain it.

The plan service registers a loader with `set_plan_loader(fn)`, where fn(plan_id) -> PlanBundle.
Until then `get_plan_bundle` tries `thula.service.plans.plan_bundle` and otherwise reports that no loader is set.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from thula.solver.model import Instance


@dataclass
class PlanBundle:
    plan_id: str
    inst: Instance
    assignment: dict[str, str | None]
    granted: set[str]
    scenario_id: str = "default"
    rulebook_id: str = ""
    chains: list[Any] = field(default_factory=list)  # thula.solver.chains.Chain
    metrics: dict[str, dict[str, Any]] = field(default_factory=dict)  # {"before"|"baseline"|"thula": plan_metrics}
    critical_posts: set[str] = field(default_factory=set)


class PlanNotAvailable(LookupError):
    pass


_loader: Callable[[str], PlanBundle] | None = None


def set_plan_loader(fn: Callable[[str], PlanBundle] | None) -> None:
    global _loader
    _loader = fn


def get_plan_bundle(plan_id: str) -> PlanBundle:
    if _loader is not None:
        return _loader(plan_id)
    try:
        from thula.service import plans  # type: ignore[attr-defined]

        fn = getattr(plans, "plan_bundle")
    except (ImportError, AttributeError) as e:
        raise PlanNotAvailable("plan loader not configured (thula.service.plans.plan_bundle missing)") from e
    return fn(plan_id)
