"""Synthetic intake samples for the photo and voice demos (no real person; see data/samples/README.md).

    python3 scripts/make_samples.py form            # data/samples/transfer-request-form-en.jpg (needs Pillow)
    python3 scripts/make_samples.py voice PROJECT   # data/samples/voice-request-si.wav (Gemini TTS on Vertex AI)
"""

from __future__ import annotations

import base64
import json
import random
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "samples"

# Teacher T00042 of the synthetic district (Lindula Sinhala M.V., 4 years there). Name, NIC and phone are invented.
FORM = [
    ("Teacher number", "T00042"),
    ("Name with initials", "W. A. Nimali Rathnayake"),
    ("NIC number", "198845602318"),
    ("Mobile", "077 452 1980"),
    ("Present school", "Lindula Sinhala Maha Vidyalaya"),
    ("Years at present school", "4 years"),
    ("Subject / medium / level", "Primary, Sinhala medium"),
    ("Reason for the transfer", "My daughter has asthma and needs"),
    ("", "regular treatment at Nuwara Eliya"),
    ("", "General Hospital. The bus from Lindula"),
    ("", "takes too long on clinic days."),
    ("Schools requested (in order)", "1. Vidyasekhara Primary School"),
    ("", "2. Sri Senananda Maha Vidyalaya"),
]

VOICE_SI = ("මගේ ගුරු අංකය ටී සුන්‍ය සුන්‍ය සුන්‍ය හතර දෙක. මම ලිඳුල සිංහල මහා විද්‍යාලයේ අවුරුදු හතරක් සේවය කරනවා. "
            "මගේ දුවට ඇදුම රෝගය තියෙනවා, නුවරඑළිය මහ රෝහලේ නිතර ප්‍රතිකාර ගන්න ඕනේ. "
            "ඒ නිසා විද්‍යාශේඛර ප්‍රාථමික විද්‍යාලයට, නැත්නම් ශ්‍රී සේනානන්ද මහා විද්‍යාලයට මාරුවක් ඉල්ලනවා.")


def form() -> Path:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    W, H = 1240, 1754
    img = Image.new("RGB", (W, H), (250, 248, 240))
    d = ImageDraw.Draw(img)
    f = "/System/Library/Fonts/Helvetica.ttc"
    hand = "/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf"
    title, label, small = ImageFont.truetype(f, 40), ImageFont.truetype(f, 26), ImageFont.truetype(f, 20)
    ink = ImageFont.truetype(hand, 34)
    d.text((W // 2, 110), "APPLICATION FOR TEACHER TRANSFER", font=title, fill="black", anchor="mm")
    d.text((W // 2, 160), "Annual transfers 2027  -  Nuwara Eliya zone", font=label, fill="black", anchor="mm")
    y = 260
    rnd = random.Random(7)
    for lab, val in FORM:
        if lab:
            y += 30
            d.text((90, y), lab + ":", font=label, fill="black")
        d.line((470, y + 38, 1150, y + 38), fill=(120, 120, 120), width=2)
        d.text((480 + rnd.randint(-4, 4), y - 4 + rnd.randint(-3, 3)), val, font=ink, fill=(20, 40, 120))
        y += 62
    d.text((90, y + 80), "Signature of applicant: ...........................      Date: 2026-12-09", font=label, fill="black")
    d.text((W // 2, H - 60), "SYNTHETIC DEMO DOCUMENT - not a real person or a real application", font=small,
           fill=(150, 0, 0), anchor="mm")
    # look like a phone photo: slight rotation, shading, blur, JPEG
    img = img.rotate(1.3, resample=Image.BICUBIC, expand=True, fillcolor=(90, 85, 80))
    shade = Image.linear_gradient("L").resize(img.size).point(lambda v: 235 + v // 12)
    img = Image.composite(img, Image.new("RGB", img.size, (0, 0, 0)), shade).filter(ImageFilter.GaussianBlur(0.6))
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "transfer-request-form-en.jpg"
    img.save(p, quality=80)
    return p


def voice(project: str) -> Path:
    tok = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
    url = (f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/"
           "gemini-2.5-flash-tts:generateContent")
    body = {"contents": [{"role": "user", "parts": [{"text": "Read this clearly, like a teacher leaving a voice message: "
                                                             + VOICE_SI}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}}}}}
    req = urllib.request.Request(url, json.dumps(body).encode(), {
        "Authorization": f"Bearer {tok}", "x-goog-user-project": project, "Content-Type": "application/json"})
    r = json.load(urllib.request.urlopen(req, timeout=120))
    part = r["candidates"][0]["content"]["parts"][0]["inlineData"]
    pcm = base64.b64decode(part["data"])
    rate = int(part.get("mimeType", "rate=24000").split("rate=")[-1].split(";")[0])
    p = OUT / "voice-request-si.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(pcm)
    return p


if __name__ == "__main__":
    print(form() if sys.argv[1] == "form" else voice(sys.argv[2]))
