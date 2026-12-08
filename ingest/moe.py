"""Ministry of Education 2024 school census tables -> data/derived/calibration.json.

Source: MoE Data Management Portal, 2024 statistics (https://dmb.moe.gov.lk/showStat2024.php).
Teacher tables by district (section 06) are marked "Pending" on the portal, so teachers by school type in the
district are *estimated* from the district total (table 2.6) and national students-per-teacher ratios by school
type (tables 2.2, 2.3). Every estimate is labelled `estimate` with its method.

Run:  python -m ingest.moe --district "Nuwara Eliya" [--download]
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw" / "moe2024"
DERIVED = REPO / "data" / "derived"
BASE = "https://dmb.moe.gov.lk/2024"
UA = "Mozilla/5.0 (compatible; thula-research/0.1)"

TABLES: dict[str, tuple[str, str]] = {
    # id: (portal path, title)
    "1.3": ("01/01_Excel/Tbl20240103", "List of Provincial Schools - Central Province 2024"),
    "1.9": ("01/01_Excel/Tbl20240109", "List of Provincial Schools - Uva Province 2024"),
    "2.2": ("02/02_Excel/Tbl20240202", "Teachers 2024 (national, by type of school)"),
    "2.3": ("02/02_Excel/Tbl20240203", "Students 2024 (national, by type of school and medium)"),
    "2.6": ("02/02_Excel/Tbl20240206", "Government schools, students and teachers by district 2024"),
    "3.1": ("03/03_Excel/Tbl20240301", "Government schools by type of school 2024"),
    "3.2": ("03/03_Excel/Tbl20240302", "National and provincial schools 2024"),
    "3.3": ("03/03_Excel/Tbl20240303", "Government schools by medium 2024"),
    "4.12": ("04/04_Excel/Tbl20240412", "Total A/L students by medium 2024"),
    "4.13": ("04/04_Excel/Tbl20240413", "Total (1-13) students by medium 2024"),
    "4.14": ("04/04_Excel/Tbl20240414", "Students by type of school 2024"),
    "5.12": ("05/05_Excel/Tbl20240512", "Total A/L students in national schools 2024"),
}

# External figures (not MoE tables), quoted with their source; see project doc Appendix C [1].
RTI_CENTRAL = {
    "source": "The Morning, 22 Sep 2026, Ministry RTI response (project doc source [1])",
    "vacancies_total": 6961, "sinhala": 4420, "tamil": 2280, "english": 261,
}
CENTRAL_DISTRICTS = ("Kandy", "Matale", "Nuwara Eliya")
NATIONAL_TEACHER_PLAN = {
    "source": "The Morning, 25 Oct 2026 (project doc source [2]); RTI vacancies 40,185 (source [1])",
    "new_teachers_planned": 30000, "vacancies_national": 40185,
}
# Assumption used to estimate national-school enrolment from their A/L enrolment (table 5.12).
NATIONAL_AL_SHARE = 0.20

log = logging.getLogger("ingest.moe")


def path_of(tid: str) -> Path:
    return RAW / f"{Path(TABLES[tid][0]).name}.xlsx"


def download(ids: list[str] | None = None, force: bool = False) -> list[Path]:
    RAW.mkdir(parents=True, exist_ok=True)
    out = []
    for tid in ids or list(TABLES):
        p = path_of(tid)
        if p.exists() and not force:
            out.append(p)
            continue
        req = urllib.request.Request(f"{BASE}/{TABLES[tid][0]}.xlsx", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - fixed public https URL
            p.write_bytes(r.read())
        out.append(p)
    return out


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z]", "", str(s).lower())


def _sheet(tid: str):
    import pandas as pd

    return pd.read_excel(path_of(tid), header=None)


def district_row(tid: str, district: str) -> list[Any]:
    """The row of a by-district table whose district cell matches (tolerates 'Nuwaraeliya')."""
    df = _sheet(tid)
    key = _norm(district)
    for _, row in df.iterrows():
        cells = [_norm(c) for c in row.tolist()[:3]]
        if key in cells:
            return row.tolist()
    raise KeyError(f"{district} not found in table {tid}")


def _labelled_pairs(tid: str) -> dict[str, float]:
    """National summary tables (2.2, 2.3): label cell followed by a number cell."""
    df = _sheet(tid)
    out: dict[str, float] = {}
    for _, row in df.iterrows():
        vals = row.tolist()
        for i in range(len(vals) - 1):
            if isinstance(vals[i], str) and isinstance(vals[i + 1], (int, float)) and vals[i + 1] == vals[i + 1]:
                out.setdefault(vals[i].strip(), float(vals[i + 1]))
    return out


def build_calibration(district: str = "Nuwara Eliya") -> dict[str, Any]:
    r26 = district_row("2.6", district)
    schools_total, students_total, teachers_total = int(r26[2]), int(r26[3]), int(r26[4])
    r32 = district_row("3.2", district)
    national_schools, provincial_schools = int(r32[2]), int(r32[3])
    r31 = district_row("3.1", district)
    schools_by_type = dict(zip(["1AB", "1C", "Type2", "Type3"], map(int, r31[2:6])))
    r33 = district_row("3.3", district)
    schools_by_medium = dict(zip(["S", "T", "S/T", "S/E", "T/E", "S/T/E"], map(int, r33[2:8])))
    r413 = district_row("4.13", district)
    students_by_medium = {"si": int(r413[4]), "ta": int(r413[7]), "bilingual": int(r413[10])}
    r414 = district_row("4.14", district)
    students_by_type = {"1AB": int(r414[4]), "1C": int(r414[7]), "Type2": int(r414[10]), "Type3": int(r414[13])}
    r412 = district_row("4.12", district)
    al_by_medium = {"si": int(r412[4]), "ta": int(r412[7]), "en": int(r412[10])}
    r512 = district_row("5.12", district)
    al_national = {"si": int(r512[4]), "ta": int(r512[7]), "bilingual": int(r512[10])}

    t22, t23 = _labelled_pairs("2.2"), _labelled_pairs("2.3")
    types = {"1AB": "1AB schools", "1C": "1C schools", "Type2": "Type 2 schools", "Type3": "Type 3 schools"}
    str_by_type = {k: round(t23[v] / t22[v], 3) for k, v in types.items()}

    # Teachers by type: district total split in proportion to students/STR (national ratios).
    raw = {k: students_by_type[k] / str_by_type[k] for k in types}
    scale = teachers_total / sum(raw.values())
    teachers_by_type = {k: round(v * scale) for k, v in raw.items()}

    # National schools (excluded from the provincial demo): enrolment estimated from their A/L enrolment.
    nat_al = sum(al_national.values())
    nat_students = round(nat_al / NATIONAL_AL_SHARE)
    nat_teachers = round(nat_students / str_by_type["1AB"] * scale)
    nat_si_share = al_national["si"] / nat_al if nat_al else 0.5
    prov_students_by_medium = {
        "si": students_by_medium["si"] - round(nat_students * nat_si_share),
        "ta": students_by_medium["ta"] - round(nat_students * (1 - nat_si_share)),
    }
    prov_students_by_type = dict(students_by_type, **{"1AB": students_by_type["1AB"] - nat_students})
    prov_al = {"si": al_by_medium["si"] - al_national["si"], "ta": al_by_medium["ta"] - al_national["ta"]}

    central_teachers = sum(int(district_row("2.6", d)[4]) for d in CENTRAL_DISTRICTS)
    vac_rate = RTI_CENTRAL["vacancies_total"] / (central_teachers + RTI_CENTRAL["vacancies_total"])
    prov_teachers = teachers_total - nat_teachers
    return {
        "district": district,
        "sources": {tid: {"title": TABLES[tid][1], "url": f"{BASE}/{TABLES[tid][0]}.xlsx"}
                    for tid in ("2.2", "2.3", "2.6", "3.1", "3.2", "3.3", "4.12", "4.13", "4.14", "5.12")},
        "real": {
            "schools_total": schools_total, "national_schools": national_schools, "provincial_schools": provincial_schools,
            "schools_by_type": schools_by_type, "schools_by_medium": schools_by_medium,
            "students_total": students_total, "students_by_medium": students_by_medium,
            "students_by_type": students_by_type, "al_students_by_medium": al_by_medium,
            "al_students_national_schools": al_national, "teachers_total": teachers_total,
            "national_students_per_teacher_by_type": str_by_type,
            "central_province_teachers_2024": central_teachers,
            "rti_central_vacancies_2026": RTI_CENTRAL,
            "national_teacher_plan": NATIONAL_TEACHER_PLAN,
        },
        "estimate": {
            "teachers_by_type": {"value": teachers_by_type,
                                 "method": "district teachers (2.6) split by students by type (4.14) / national STR by type (2.2, 2.3)"},
            "national_school_students": {"value": nat_students,
                                         "method": f"national-school A/L students (5.12) / assumed A/L share {NATIONAL_AL_SHARE}"},
            "national_school_teachers": {"value": nat_teachers, "method": "national-school students / 1AB national STR"},
            "provincial_teachers": {"value": prov_teachers, "method": "district teachers - national-school teachers"},
            "provincial_students_by_medium": {"value": prov_students_by_medium, "method": "4.13 minus national estimate split by 5.12 medium shares"},
            "provincial_students_by_type": {"value": prov_students_by_type, "method": "4.14 with national estimate removed from 1AB"},
            "provincial_al_students_by_medium": {"value": prov_al, "method": "4.12 minus 5.12"},
            "vacancy_rate": {"value": round(vac_rate, 4),
                             "method": "Central Province RTI vacancies (Sep 2026) / (Central teachers 2024 + vacancies); "
                                       "applied to the district; years differ (2024 counts vs 2026 vacancies)"},
            "required_places_provincial": {"value": round(prov_teachers / (1 - vac_rate)),
                                           "method": "provincial teachers / (1 - vacancy rate)"},
            "recruit_ratio": {"value": round(NATIONAL_TEACHER_PLAN["new_teachers_planned"] / NATIONAL_TEACHER_PLAN["vacancies_national"], 3),
                              "method": "planned new teachers / national vacancies; the union expects fewer"},
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--district", default="Nuwara Eliya")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--out", type=Path, default=DERIVED / "calibration.json")
    a = ap.parse_args()
    if a.download:
        download()
    cal = build_calibration(a.district)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(cal, indent=2, ensure_ascii=False))
    e = cal["estimate"]
    print(f"{a.district}: teachers {cal['real']['teachers_total']} (provincial est. {e['provincial_teachers']['value']}), "
          f"students {cal['real']['students_total']}, vacancy rate {e['vacancy_rate']['value']}, "
          f"required places {e['required_places_provincial']['value']} -> {a.out}")


if __name__ == "__main__":
    main()
