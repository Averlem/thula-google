# Guard label set (SYNTHETIC)

`data/synthetic_guard_v1.jsonl` is one JSON object per line:

```json
{"id": "syn-0001", "text": "...", "language": "en|si|ta|mixed",
 "spans": [{"start": 11, "end": 23, "label": "NAME"}],
 "reason_category": "medical|spouse|hardship_service|children_schooling|other",
 "synthetic": true, "school": "...", "years_at_station": 7}
```

- **Labels:** NAME, NIC, PHONE, EMAIL, ADDRESS, MEDICAL. Offsets are character offsets into `text`, end-exclusive.
- **Content:** all people, numbers and addresses are invented by `generate.py`. No real personal data is used.
- **Limits:** the set is templated. Numbers measured on it show the pipeline works, not real-world accuracy. Report
  them as "synthetic set". A hand-labelled set from real (consented, anonymised) phrasing is needed before any
  claim about real-world accuracy.
- **Review:** the Sinhala and Tamil templates need native-speaker review.

## Held-out set: `data/heldout_guard_v1.jsonl` (SYNTHETIC)

80 rows, 20 each in `en`, `si`, `ta` and `mixed` (Sinhala or Tamil script mixed with English, plus a few romanised
Sinhala/Tamil messages). Same schema as above, plus `"heldout": true`; ids are `h-<language>-NNN`; `school` and
`years_at_station` are `null` when the text does not state them. Written by `heldout.py` (deterministic):

```
python guard/train/heldout.py
python eval/guard/run.py --mode rules --data guard/train/data/heldout_guard_v1.jsonl
```

- **Why it exists:** the templated v1 set is circular for the rule layer. Its names follow "My name is ..." /
  "මගේ නම ..." / "என் பெயர் ..." and its conditions come from `MEDICAL_TERMS`, so the rules alone score recall 1.0
  there. That number says nothing about what the model adds.
- **What it measures:** open-vocabulary detection. Names appear in signatures, "my husband X", "From: X",
  "this is X", "எனது பெயர் X" and similar positions the rule regexes do not match (a few `Mr./Mrs./Ms.` forms are
  kept as a control). No MEDICAL span contains a `MEDICAL_TERMS` term (the generator asserts it): kidney stones,
  slipped disc, thalassaemia, dengue, migraine, stroke, miscarriage, and so on, in all three scripts. Addresses are
  free-form; only some follow the `No. 12, Road, Town` pattern the ADDRESS regex catches. NIC, phone and email
  use the formats the rules parse, as a control.
- **Not labelled:** school and town names, including school names that contain a person's name (Sri Jems Pieris
  Vidyalaya, Paynter Memorial School). Hospitals and workplaces are not labelled either.
- **Content:** hand-written in the generator script, not templated. All people, NICs (random), phone numbers
  (random 07X), emails (example.com / example.org) and addresses are invented; the school names are real Nuwara
  Eliya schools from the MoE list.
- **Limits:** the Sinhala, Tamil and code-mixed texts are machine-written and have NOT been proofread by a native
  speaker. It is a small set (126 NAME, 56 MEDICAL, 20 ADDRESS gold spans), and a synthetic one: report its numbers
  as "synthetic held-out set", not real-world accuracy.
