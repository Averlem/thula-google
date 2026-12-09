# Intake samples (synthetic)

Test inputs for the photo and voice intake flows. Both are for teacher **T00042** of the synthetic district
(Lindula Sinhala M.V., 4 years there). The name, NIC number and phone number on the form are invented; the guard
should redact them. The schools named are real Nuwara Eliya schools, written out in full the way a teacher would.

| File | What | Made by |
|---|---|---|
| `transfer-request-form-en.jpg` | A filled paper transfer request, rendered to look like a phone photo (slight tilt, shading, blur, JPEG). Entries in a handwriting font. | `python3 scripts/make_samples.py form` (Pillow) |
| `voice-request-si.wav` | A 30-second Sinhala voice note asking for the same transfer. | `python3 scripts/make_samples.py voice <project>`: Gemini TTS (`gemini-2.5-flash-tts`) on Vertex AI |

Expected extraction: reason **medical** (daughter's asthma, treatment at Nuwara Eliya General Hospital), 4 years at
the present school, preferred schools **Vidyasekhara P.S. (S5539)** then **Sri Senananda M.V. (S5009)**.

Limits: a font is not handwriting, and synthesised speech is cleaner than a phone recording in a staff room.
These samples show that the pipeline works end to end; they do not measure accuracy on real teachers' forms or
voices.
