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
