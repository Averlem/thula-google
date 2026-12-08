# Data assumptions

Thula's prototype uses **real school data and synthetic people**. Teacher-level data is not public: the MoE
portal's teacher tables (section 06) are marked "Pending". No real personal data is used anywhere.

Regenerate everything:

```
python -m ingest.moe --district "Nuwara Eliya"      # -> data/derived/calibration.json
python -m ingest.osm --district "Nuwara Eliya"      # -> data/derived/schools_geo.json, osm_review.json, quality.json
python -m thula.synth --out data/synthetic/out/nuwara-eliya.json
```

## Real inputs

| What | Source | Used for |
|---|---|---|
| 543 provincial schools in Nuwara Eliya: name, zone, division, type, grade span, medium | MoE 2024 table 1.3 (Tbl20240103) | the school list |
| District totals: 551 schools, 146,564 students, 9,532 teachers | table 2.6 | calibration |
| 8 national and 543 provincial schools | table 3.2 | national schools excluded from the demo |
| Students by medium (Sinhala 56,785; Tamil 87,301; bilingual 2,202) | table 4.13 | enrolment raking |
| Students by school type (1AB 41,497; 1C 43,826; Type 2 32,844; Type 3 28,585) | table 4.14 | enrolment raking |
| A/L students by medium (Sinhala 6,778; Tamil 7,084; English 84) | table 4.12 | A/L enrolment |
| A/L students in national schools (2,265) | table 5.12 | removing national schools |
| National students per teacher by type (1AB 19.4; 1C 15.2; Type 2 11.4; Type 3 17.4) | tables 2.2, 2.3 | post counts |
| Central Province vacancies: 6,961 (Ministry RTI, Sep 2026) | The Morning, 22 Sep 2026 (project doc [1]) | vacancy rate |
| 30,000 planned new teachers vs 40,185 vacancies nationally | project doc [1], [2] | recruit ratio |
| School locations for 72 schools (13%) | OpenStreetMap via Overpass, name-matched (ingest/osm.py) | map, distances |
| Circular 20/2007 (National Teacher Transfer Policy) | moe.gov.lk | rulebook |

## Estimates (method in calibration.json)

| Estimate | Value | Method |
|---|---|---|
| National-school students in the district | 11,325 | national-school A/L students / assumed A/L share 0.20 |
| National-school teachers | 584 | the line above / 1AB students-per-teacher, scaled to the district total |
| Provincial teachers (calibration target) | 8,948 | 9,532 - 584 |
| Vacancy rate | 17.72% | Central RTI vacancies / (Central teachers 2024 + vacancies). The years differ (2024 counts, 2026 vacancies), and the Central rate is applied to this district. |
| Required places (target) | 10,876 | provincial teachers / (1 - vacancy rate) |
| Recruit ratio | 0.747 | 30,000 planned / 40,185 vacancies. The union expects fewer; lower it to test a pessimistic case. |

## Synthetic choices (api/thula/synth.py)

- **Locations.** OSM match where accepted (score >= 85, one-to-one). Otherwise the centroid of OSM-matched schools in the same education division, plus a ~1 km synthetic offset (471 schools). Otherwise the zone office location (0 schools at present). Every school records its location source.
- **School class** (the Board's classification is not public). P(class | type): 1AB 35% more popular / 45% popular / 20% non-popular; 1C 35/40/25 popular / non-popular / difficult; Type 2 10/35/40/15 popular / non-popular / difficult / very difficult; Type 3 5/25/45/25.
- **Enrolment.** A lognormal start by type (1AB 1,100; 1C 550; Type 2 280; Type 3 110; sigma 0.35), split evenly across a school's mediums, then raked (IPF, 40 rounds) to the provincial totals by type and by medium. A/L is 15% of enrolment in grade-13 schools, scaled to the provincial A/L totals by medium (capped at 45% of a school).
- **Posts.** Teacher need per (school, medium) = enrolment / national students-per-teacher for its type. A/L needs 1 teacher per 12 A/L students, split across streams (arts, commerce, plus four science subjects in 1AB). The rest is split across primary and secondary by grade counts. Secondary is split maths 17%, science 15%, English 13%, first language 15%, history 10%, religion 10%, ICT 8% (other subjects are not modelled). One global scale k is fitted by bisection so total places equal the target. Non-core posts under 0.5 teachers are dropped. In S/E schools, Sinhala-stream maths and science are English medium.
- **Vacancies.** Relative propensity by class (more popular 0, popular .03, non-popular .10, difficult .20, very difficult .30), +.08 for shortage subjects, +.05 for Tamil medium. These are scaled by one factor (bisection, capped at .9 per post) so the expected district vacancy share equals 17.72%. Popular schools get +1 teacher with probability .08 (mild overstaffing, News 1st, Jul 2025).
- **Teachers.** Years at station ~ exponential (mean 7 in difficult schools, 5 otherwise, +0.5, capped at 18). Service = years + U(0, 15). Age = 23 + service + U(0, 6), capped at 59. Pregnant with p = .03 if under 40.
- **Home areas** are education divisions (centroid of their schools). Teachers in difficult schools have a town-zone home with p = .45 (Nuwara Eliya and Hatton zones). Otherwise 75% live in the school's own division and the rest in a random division. Home = division centroid + ~2 km offset.
- **Requests.** P(apply) = .65 if the home is more than 15 km from the school, else .12, times .35 if minimum service is not yet met. Preferences are 2-5 schools with the same post type, nearest to home with U(0, 6) km noise. Reasons: spouse .35, children's schooling .20, medical .12, hardship service .18, other .15. Medical evidence is present with p = .8. Years waited = (years at station - minimum service) x U(0.3, 1).
- **Recruits.** Each vacancy in a first-appointment school (very difficult, difficult, non-popular; NTTP 3.4 iii) gets a recruit of that post type with p = recruit ratio. Home is a random division. Merit ~ U(40, 95).
- **Audit-only attributes** (never read by the optimiser): gender (77% female, the national share in table 2.2) and ethnicity correlated with medium (95%).

All randomness comes from `random.Random(seed)` with sorted iteration, so the same seed gives identical output
across processes and machines.
