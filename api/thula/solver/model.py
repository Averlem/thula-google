"""Plain data model for one placement instance (one district, one cycle)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

LatLon = tuple[float, float]


@dataclass(frozen=True)
class School:
    id: str
    name: str
    zone: str
    school_class: str  # more_popular | popular | non_popular | difficult | very_difficult
    lat: float
    lon: float
    scope: str = "provincial"
    division: str = ""
    students: int = 0


@dataclass(frozen=True)
class Post:
    """A cadre line: (school, subject, medium, level) with a required count."""

    school_id: str
    subject: str
    medium: str
    level: str
    required: int
    students_served: int = 0

    @property
    def id(self) -> str:
        return post_id(self.school_id, self.subject, self.medium, self.level)


def post_id(school_id: str, subject: str, medium: str, level: str) -> str:
    return f"{school_id}|{subject}|{medium}|{level}"


@dataclass(frozen=True)
class Request:
    preferred_schools: tuple[str, ...]  # rank order, at most 5
    reason: str = "other"
    evidence_ok: bool = True
    years_waited: float = 0.0


@dataclass
class Teacher:
    id: str
    post_id: str
    years_at_station: float
    home: LatLon
    age: int = 40
    pregnant: bool = False
    hardship_years: dict[str, float] = field(default_factory=dict)  # school_class -> years served
    service_years: float = 0.0
    request: Request | None = None
    home_area: str | None = None  # key for cached road distances
    # protected attributes: audit only, never read by the optimiser
    audit: dict[str, Any] = field(default_factory=dict)


@dataclass
class Recruit:
    id: str
    subject: str
    medium: str
    level: str
    home: LatLon
    merit: float = 0.0
    home_area: str | None = None
    audit: dict[str, Any] = field(default_factory=dict)


@dataclass
class Scenario:
    """Everything that is a policy *choice* rather than a written rule. Shown in the policy lab."""

    id: str = "baseline-scenario"
    policy_overrides: dict[str, Any] = field(default_factory=dict)
    subject_weight: dict[str, float] = field(default_factory=lambda: {"*": 1.0})
    level_weight: dict[str, float] = field(default_factory=lambda: {"al": 2.0, "secondary": 1.5, "primary": 1.0})
    class_multiplier: dict[str, float] = field(default_factory=lambda: {
        "very_difficult": 2.0, "difficult": 1.5, "non_popular": 1.2, "popular": 1.0, "more_popular": 1.0})
    coverage_floor: dict[str, float] = field(default_factory=dict)  # "zone|medium" -> min fill rate
    pref_points: tuple[int, ...] = (50, 40, 30, 20, 10)  # stage 3, by preference rank
    commute_weight: float = 1.0  # stage 3 penalty per km moved (movers only)
    excess_weight: int = 20  # stage 3 penalty per surplus teacher
    max_move_km: float = 60.0  # scale bound for transfers
    max_recruit_km: float | None = None
    stage_time_s: float = 30.0
    deterministic_time: float = 60.0
    seed: int = 20261208
    workers: int = 8


@dataclass
class Instance:
    district: str
    schools: dict[str, School]
    posts: dict[str, Post]
    teachers: list[Teacher]
    recruits: list[Recruit]
    road_km: dict[tuple[str, str], float] = field(default_factory=dict)  # (home_area or school_id, school_id) -> km

    def __post_init__(self) -> None:
        self.teacher_by_id = {t.id: t for t in self.teachers}
        self.recruit_by_id = {r.id: r for r in self.recruits}
        self.posts_at: dict[str, list[Post]] = {}
        for p in self.posts.values():
            self.posts_at.setdefault(p.school_id, []).append(p)

    def initial_count(self) -> dict[str, int]:
        c = {pid: 0 for pid in self.posts}
        for t in self.teachers:
            c[t.post_id] = c.get(t.post_id, 0) + 1
        return c

    def km(self, origin: LatLon, origin_key: str | None, school_id: str, measure: str = "straight_line") -> float:
        s = self.schools[school_id]
        if measure == "road" and origin_key and (origin_key, school_id) in self.road_km:
            return self.road_km[(origin_key, school_id)]
        return haversine_km(origin, (s.lat, s.lon))


def haversine_km(a: LatLon, b: LatLon) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def group_key(pid: str) -> tuple[str, str, str]:
    """(subject, medium, level) of a post id. Moves never change it, so groups are independent sub-problems."""
    _, subject, medium, level = pid.split("|")
    return subject, medium, level


def subinstance(inst: Instance, key: tuple[str, str, str]) -> Instance:
    posts = {pid: p for pid, p in inst.posts.items() if (p.subject, p.medium, p.level) == key}
    teachers = [t for t in inst.teachers if t.post_id in posts]
    recruits = [r for r in inst.recruits if (r.subject, r.medium, r.level) == key]
    return Instance(inst.district, inst.schools, posts, teachers, recruits, inst.road_km)
