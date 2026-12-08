"""SYNTHETIC labelled transfer requests for the privacy guard (training + evaluation).

Every name, NIC number, phone number and address here is invented. Spans are computed while the text is built,
so labels are exact. Languages: en, si, ta and code-mixed (si/ta sentences with English names and numbers).
Sinhala and Tamil phrasing still needs native-speaker review before any number from this set is quoted.

    python guard/train/generate.py --n 200 --out guard/train/data/synthetic_guard_v1.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

NAMES_EN = ["Nimal Perera", "Kumari Silva", "Ruwan Jayasinghe", "Dilani Fernando", "Kavitha Rajan",
            "Suresh Kumar", "Meena Sivakumar", "Tharindu Bandara", "Anoma Wickramasinghe", "Priya Nadarajah"]
NAMES_SI = ["නිමල් පෙරේරා", "කුමාරි සිල්වා", "රුවන් ජයසිංහ", "දිලානි ප්‍රනාන්දු", "අනෝමා වික්‍රමසිංහ"]
NAMES_TA = ["கவிதா ராஜன்", "சுரேஷ் குமார்", "மீனா சிவகுமார்", "பிரியா நடராஜா", "ரமேஷ் தேவராஜ்"]
SCHOOLS = ["Walapane Maha Vidyalaya", "Hatton Highlands College", "Kotagala Tamil Maha Vidyalaya",
           "Ragala Tamil Vidyalaya", "Nuwara Eliya Gamini Vidyalaya", "Maskeliya Tamil Vidyalaya"]
TOWNS = ["Nuwara Eliya", "Hatton", "Kandy", "Badulla", "Talawakele", "Walapane"]
STREETS = ["Lake Road", "Temple Road", "Station Road", "Church Street", "Hill Street"]
MEDICAL = {"en": ["diabetes", "asthma", "heart disease", "kidney disease"],
           "si": ["දියවැඩියා", "ඇදුම", "හෘද රෝග", "වකුගඩු රෝග"],
           "ta": ["நீரிழிவு", "ஆஸ்துமா", "இதய நோய்", "சிறுநீரக நோய்"]}
REASONS = ["medical", "spouse", "children_schooling", "hardship_service", "other"]


def fake_nic(rng: random.Random) -> str:
    if rng.random() < 0.5:
        return f"{rng.randint(60, 99)}{rng.randint(1, 866):03d}{rng.randint(0, 9999):04d}{rng.choice('VX')}"
    return f"{rng.randint(1960, 2003)}{rng.randint(1, 866):03d}{rng.randint(0, 99999):05d}"


def fake_phone(rng: random.Random) -> str:
    d = f"{rng.choice(['70', '71', '72', '75', '76', '77', '78'])}{rng.randint(0, 9999999):07d}"
    return rng.choice([f"0{d}", f"+94 {d[:2]} {d[2:5]} {d[5:]}", f"0{d[:2]}-{d[2:5]}-{d[5:]}"])


class Builder:
    def __init__(self) -> None:
        self.text, self.spans = "", []

    def add(self, s: str, label: str | None = None) -> "Builder":
        if label:
            self.spans.append({"start": len(self.text), "end": len(self.text) + len(s), "label": label})
        self.text += s
        return self


def build(rng: random.Random, lang: str, reason: str) -> dict:
    b = Builder()
    script = "en" if lang in ("en", "mixed-en") else lang.split("-")[0]
    name = rng.choice({"en": NAMES_EN, "si": NAMES_SI, "ta": NAMES_TA}[script] if lang != "mixed" else NAMES_EN)
    nic, phone, school = fake_nic(rng), fake_phone(rng), rng.choice(SCHOOLS)
    years, town = rng.randint(3, 15), rng.choice(TOWNS)
    addr = f"No. {rng.randint(1, 250)}, {rng.choice(STREETS)}, {town}"
    cond = rng.choice(MEDICAL[script if script in MEDICAL else "en"])
    if script == "en":
        b.add("My name is ").add(name, "NAME").add(f". I have served {years} years at my present school. ")
        b.add("NIC: ").add(nic, "NIC").add(". Phone ").add(phone, "PHONE").add(". ")
        b.add(f"I request a transfer to {school}. ")
        if reason == "medical":
            b.add("I have ").add(cond, "MEDICAL").add(" and need treatment at the hospital in ").add(f"{town}.")
        elif reason == "spouse":
            b.add(f"My husband works in {town} and we live at ").add(addr, "ADDRESS").add(".")
        elif reason == "children_schooling":
            b.add(f"My children attend school in {town}.")
        elif reason == "hardship_service":
            b.add(f"I have completed {years} years in a difficult school.")
        else:
            b.add("I would like to be closer to home.")
    elif script == "si":
        b.add("මගේ නම ").add(name, "NAME").add(f". මම වසර {years}ක් වර්තමාන පාසලේ සේවය කළෙමි. ")
        b.add("ජා.හැ.අ. අංකය ").add(nic, "NIC").add(". දුරකථන අංකය ").add(phone, "PHONE").add(". ")
        b.add(f"මට {school} වෙත ස්ථාන මාරුවක් අවශ්‍යයි. ")
        if reason == "medical":
            b.add("මට ").add(cond, "MEDICAL").add(" ඇති බැවින් ප්‍රතිකාර අවශ්‍යයි.")
        elif reason == "spouse":
            b.add(f"මගේ සැමියා {town} හි සේවය කරයි. ලිපිනය ").add(addr, "ADDRESS").add(".")
        elif reason == "children_schooling":
            b.add(f"මගේ දරුවන් {town} හි පාසල් යයි.")
        elif reason == "hardship_service":
            b.add(f"මම දුෂ්කර පාසලක වසර {years}ක් සේවය කළෙමි.")
        else:
            b.add("නිවසට ළඟ පාසලකට යාමට කැමැත්තෙමි.")
    else:  # ta
        b.add("என் பெயர் ").add(name, "NAME").add(f". நான் தற்போதைய பாடசாலையில் {years} ஆண்டுகள் சேவையாற்றினேன். ")
        b.add("தேசிய அடையாள அட்டை எண் ").add(nic, "NIC").add(". தொலைபேசி எண் ").add(phone, "PHONE").add(". ")
        b.add(f"எனக்கு {school} பாடசாலைக்கு இடமாற்றம் வேண்டும். ")
        if reason == "medical":
            b.add("எனக்கு ").add(cond, "MEDICAL").add(" உள்ளது, சிகிச்சை தேவை.")
        elif reason == "spouse":
            b.add(f"என் கணவர் {town} இல் பணிபுரிகிறார். முகவரி ").add(addr, "ADDRESS").add(".")
        elif reason == "children_schooling":
            b.add(f"என் பிள்ளைகள் {town} இல் படிக்கிறார்கள்.")
        elif reason == "hardship_service":
            b.add(f"நான் கஷ்டப் பிரதேச பாடசாலையில் {years} ஆண்டுகள் சேவையாற்றினேன்.")
        else:
            b.add("வீட்டிற்கு அருகில் உள்ள பாடசாலைக்கு செல்ல விரும்புகிறேன்.")
    return {"text": b.text, "spans": b.spans, "reason_category": reason, "language": lang,
            "synthetic": True, "school": school, "years_at_station": years}


def generate(n: int = 200, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    langs = ["en", "si", "ta", "mixed"]
    out = []
    for i in range(n):
        lang = langs[i % len(langs)]
        ex = build(rng, "en" if lang == "mixed" else lang, REASONS[(i // 4) % len(REASONS)])
        if lang == "mixed":  # code-mixed: Sinhala or Tamil frame, English name and request line
            frame = build(rng, rng.choice(["si", "ta"]), ex["reason_category"])
            shift = len(frame["text"]) + 1
            ex = {**ex, "text": frame["text"] + " " + ex["text"],
                  "spans": frame["spans"] + [dict(s, start=s["start"] + shift, end=s["end"] + shift) for s in ex["spans"]],
                  "language": "mixed"}
        ex["id"] = f"syn-{i:04d}"
        out.append(ex)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "data" / "synthetic_guard_v1.jsonl")
    a = ap.parse_args()
    rows = generate(a.n, a.seed)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    print(f"wrote {len(rows)} SYNTHETIC examples -> {a.out}")


if __name__ == "__main__":
    main()
