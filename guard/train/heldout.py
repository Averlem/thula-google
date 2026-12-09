"""HELD-OUT SYNTHETIC evaluation set for the privacy guard: open-vocabulary names, addresses and medical details.

`synthetic_guard_v1.jsonl` (generate.py) is templated: names follow "My name is ..." and medical terms come from the
same lists the rule layer uses, so the rules alone score recall 1.0 on it. This set is written to measure what the
rules cannot do:
  - NAME spans sit in signatures, "my husband X", "From: X", "this is X", "எனது பெயர் X" and similar positions the
    rule regexes (_SELF_EN/_SELF_SI/_SELF_TA/_HONORIFIC) mostly do not match; a few honorific forms are kept as a
    control.
  - MEDICAL spans never contain a term from MEDICAL_TERMS (checked below).
  - ADDRESS spans are free-form; some follow the "No. 12, Road, Town" pattern the ADDRESS regex catches, most do not.
  - School and town names are not personal data and are never labelled (including school names that contain a
    person's name, e.g. Sri Jems Pieris Vidyalaya, Paynter Memorial School).

Every person, NIC, phone number, email and address is invented. NICs and phones are drawn from a seeded RNG; emails
use example.com / example.org. Texts are hand-written below with inline marks [[LABEL|entity]]; offsets are computed
by locating each entity in the final text. Sinhala and Tamil (and code-mixed) texts are machine-written and have NOT
been proofread by a native speaker.

    python guard/train/heldout.py
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = Path(__file__).parent / "data" / "heldout_guard_v1.jsonl"
LABELS = ("NIC", "PHONE", "EMAIL", "NAME", "ADDRESS", "MEDICAL")
REASONS = ("medical", "spouse", "hardship_service", "children_schooling", "other")
MARK = re.compile(r"\[\[(" + "|".join(LABELS) + r")\|(.+?)\]\]", re.S)

# (language, reason_category, school named in the text or None, years at station if stated or None, marked text)
CASES: list[tuple[str, str, str | None, int | None, str]] = [
    # ------------------------------------------------------------------ English
    ("en", "medical", "Sri Piyathissa Vidyalaya", 9,
     "Dear Sir/Madam,\nI have taught Science at Sri Piyathissa Vidyalaya for nine years. In March I was diagnosed with "
     "[[MEDICAL|kidney stones]] and the urologist at Kandy Teaching Hospital wants to see me every month until the "
     "[[MEDICAL|lithotripsy]] is done. Travelling to Kandy on school days is not possible from Nuwara Eliya, so I "
     "kindly request a transfer to a school on the Kandy side.\nThank you,\n[[NAME|Shanika Dissanayake]]\n"
     "NIC [[NIC|{nic}]]"),
    ("en", "medical", "Ginigathena M.M.V.", 7,
     "To the Zonal Director of Education, Hatton\n\nI, [[NAME|Ruwini Abeykoon]], English teacher at Ginigathena "
     "M.M.V., request a transfer to a school closer to Avissawella. I had a [[MEDICAL|slipped disc]] in 2023 and the "
     "two-hour bus journey over the hill road makes it worse every week. My doctor has advised "
     "[[MEDICAL|physiotherapy]] three times a week, which is only available in Avissawella. I have served seven years "
     "in this zone. Contact: [[PHONE|{phone}]]"),
    ("en", "medical", "Maldeniya M.V.", None,
     "Respected Madam,\nMy son [[NAME|Dinuka]] is seven and has had [[MEDICAL|febrile seizures]] since last year. He "
     "is on [[MEDICAL|sodium valproate]] and needs a check-up at Lady Ridgeway Hospital in Colombo every six weeks. "
     "Our principal, Mr. [[NAME|Rohana Wijeratne]], has agreed to release me once a replacement is found.\n"
     "Yours faithfully,\n[[NAME|Sanjeewani Ekanayake]]\nMaldeniya M.V., Kotmale"),
    ("en", "medical", "Glengie Tamil Vidyalaya", 11,
     "Sir,\nThis is to inform you that I underwent a [[MEDICAL|thyroid operation]] in January and still need "
     "[[MEDICAL|radio-iodine treatment]] at Kandy Teaching Hospital. My husband [[NAME|Sivakumar Rajendran]] works in "
     "Peradeniya, so a school around Gampola would let me continue the treatment while staying with the family. I "
     "have completed eleven years at Glengie Tamil Vidyalaya.\nThank you,\n[[NAME|M. Vasanthi]]\n[[PHONE|{phone}]]"),
    ("en", "medical", "Kolhenagama V.", None,
     "Good morning sir. I am writing about my transfer application sent in August. After "
     "[[MEDICAL|dengue haemorrhagic fever]] in July I spent four days in the ICU, and I am still under follow-up for "
     "[[MEDICAL|liver inflammation]]. The doctor has told me to avoid the 3 km walk from the bus halt to Kolhenagama "
     "V. every day. Please consider me for a school on the main road.\n- [[NAME|Thilak Senanayake]], "
     "[[EMAIL|thilak.sena82@example.com]]"),
    ("en", "medical", "Swarnadeepa Primary School", None,
     "Dear Director,\nI suffer from [[MEDICAL|chronic migraine]] and the neurologist believes the attacks are "
     "triggered by the early-morning cold and the long travel. Last term I took 19 days of medical leave because of "
     "it. I request a school in Hanguranketha town so that I can reach the clinic quickly when an attack starts.\n"
     "Regards,\n[[NAME|Nadeesha]]\n([[NAME|Nadeesha Gunasekara]], Grade 4 class teacher, Swarnadeepa Primary School)"),
    ("en", "medical", "Pannala Maha Vidyalaya", None,
     "Sir,\nMy mother [[NAME|Leelawathi Bandara]] had a [[MEDICAL|knee replacement]] in February and cannot be left "
     "alone during the day. My brother is abroad, so I am the only one who can look after her. We live at "
     "[[ADDRESS|27/3 Rambukpitiya Road, Walapane]], about 40 km from my present school. A transfer to Pannala Maha "
     "Vidyalaya or any school near Walapane town would solve the problem.\n[[NAME|Chamari Bandara]] "
     "(NIC [[NIC|{nic}]])"),
    ("en", "medical", "Sri Rathanasara K.V.", None,
     "With reference to my transfer request, I wish to add that my father suffered a [[MEDICAL|stroke]] in October "
     "and now needs help to walk and eat. He lives with us at [[ADDRESS|No. 8, Ambagaspitiya, Punduloya]] and there "
     "is nobody else at home during the day. I, [[NAME|R. M. Pradeep Rathnayake]], therefore request a transfer to "
     "Sri Rathanasara K.V. or another school near Punduloya."),
    ("en", "medical", "Robgil Tamil V.", None,
     "Dear Sir,\nI am [[MEDICAL|expecting a baby]] in May and my doctor has diagnosed [[MEDICAL|placenta previa]], so "
     "I have been told to avoid long bus journeys on rough roads. My present school, Robgil Tamil V., is reached only "
     "by an estate road. I would be grateful for a temporary attachment to a school in Hatton town.\nThank you,\n"
     "[[NAME|K. Tharshini]]\nTamil Language teacher\n[[PHONE|{phone}]]"),
    ("en", "medical", "Rathnayakapathna Vidyalaya", None,
     "Our daughter [[NAME|Hiruni]] has [[MEDICAL|thalassaemia]] and needs a [[MEDICAL|blood transfusion]] every three "
     "weeks at Kurunegala Teaching Hospital. Each visit means two days of leave for me because of the distance from "
     "Walapane. I request a transfer to a school in the Kurunegala district or the nearest zone.\n"
     "Yours sincerely,\nMrs. [[NAME|K. A. Dulani Perera]]\nRathnayakapathna Vidyalaya"),
    ("en", "spouse", None, None,
     "Sir,\nMy wife [[NAME|Anusha Wickramaratne]] has been transferred to the Ambagamuwa Divisional Secretariat from "
     "January, and our two-year-old stays with her. At the moment I travel home only at weekends. I request a transfer "
     "to a school in the Ginigathena area so that the family can live together.\nPlease call me on "
     "[[PHONE|{phone}]] if you need any documents.\n[[NAME|Kasun]]"),
    ("en", "spouse", "Al-Hidaya Muslim K.V.", None,
     "Dear Madam,\nI teach Grade 3 at Al-Hidaya Muslim K.V. My husband [[NAME|Mohamed Rizwan]] runs a pharmacy in "
     "Gampola and our home is at [[ADDRESS|112, Nawalapitiya Road, Gampola]]. Since our marriage last year I travel "
     "35 km each way. I request a transfer to a Muslim school in the Gampola zone.\n[[NAME|Fathima Rizna]]\n"
     "[[NIC|{nic}]]"),
    ("en", "children_schooling", "Kotambe Maha Vidyalaya", None,
     "Dear Sir,\nBoth our children, [[NAME|Senuli]] (Grade 5) and [[NAME|Tharul]] (Grade 2), were admitted to "
     "schools in Kandy this year. Their school day ends at 1.30 and there is no one to collect them, because I am at "
     "Kotambe Maha Vidyalaya until 2 pm and then on the bus for two hours. I kindly request a transfer to a school in "
     "the Kandy zone.\n[[NAME|Sandya Jayakody]]\n[[EMAIL|sandya.jk@example.org]]"),
    ("en", "children_schooling", "Eyrie Tamil M.V.", None,
     "Sir,\nMy daughter [[NAME|Abinaya]] will start Grade 6 at Highlands College, Hatton next year. If I remain at "
     "Eyrie Tamil M.V. in Kotmale I cannot take her to school or bring her back, because I leave home at 5.45 am. Our "
     "house is at [[ADDRESS|45/2 Dunbar Road, Hatton]]. Please consider me for any Tamil-medium school in the Hatton "
     "zone.\n[[NAME|S. Logeswaran]], Graduate Teacher (Tamil)\n[[EMAIL|logeswaran.s@example.org]]"),
    ("en", "hardship_service", "Fetteresso Tamil V.", 8,
     "Application for transfer - hardship service completed\nI have served eight years continuously at Fetteresso "
     "Tamil V., which is listed as a very difficult school; there is no bus after 2 pm and the last 4 km is a "
     "footpath. Under the annual transfer circular I am now eligible to move to a school in a more accessible area.\n"
     "Applicant: [[NAME|Murugesu Thevarajah]], NIC [[NIC|{nic}]], mobile [[PHONE|{phone}]]."),
    ("en", "hardship_service", "Kincra Tamil V.", 6,
     "Dear Sir/Madam,\nI am an ICT teacher and have worked six years at Kincra Tamil V., walking 3 km of estate road "
     "each way. My previous request in 2023 was not considered. I hope my hardship service will be taken into "
     "account this year. Kindly reply to [[EMAIL|priyanka.w.ict@example.com]].\n— [[NAME|Priyanka Wijesooriya]]"),
    ("en", "other", "Paynter Memorial School", None,
     "From: [[NAME|Chathuri Weerasinghe]]\nAddress: [[ADDRESS|'Sisila', Pattipola Road, Ambewela]]\nTo: The Zonal "
     "Director of Education, Nuwara Eliya\n\nI wish to request a transfer to Paynter Memorial School for the coming "
     "year. My parents are elderly and live alone in Nuwara Eliya town, and I would like to be near them. I will "
     "accept any school in the town."),
    ("en", "other", "Sri Jems Pieris Vidyalaya", 3,
     "Sir,\nThere is a vacancy for a Music teacher at Sri Jems Pieris Vidyalaya. Music is my main subject, but at my "
     "present school I have been teaching Civics for three years. I request a transfer so that my training can be "
     "used properly.\nThank you,\nMs. [[NAME|Iresha Madushani]]\n[[PHONE|{phone}]]"),
    ("en", "spouse", None, None,
     "Respected Sir,\nMy husband, Corporal [[NAME|Nuwan Kumara]], is attached to the army camp in Diyatalawa and "
     "cannot get a transfer for at least three more years. Our son is only 18 months old. I humbly request a transfer "
     "to a school in the Welimada or Bandarawela area so that we can live as a family.\n[[NAME|Thilini Kumara]]\n"
     "NIC No. [[NIC|{nic}]]"),
    ("en", "children_schooling", "Dayagama Sinhala V.", None,
     "Hello sir, this is [[NAME|Kavindya]] from Dayagama Sinhala V. Sorry to message on WhatsApp. My son "
     "[[NAME|Yasiru]] has his O/L exam next year and the only tuition classes are in Nuwara Eliya town, so we are "
     "moving there in January. Can I get a transfer to a town school? My number is [[PHONE|{phone}]]."),
    # ------------------------------------------------------------------ Sinhala
    ("si", "medical", "පන්නල මහා විද්‍යාලය", 6,
     "ගරු කලාප අධ්‍යාපන අධ්‍යක්ෂතුමනි,\nමා පන්නල මහා විද්‍යාලයේ වසර 6ක් සේවය කරමි. පසුගිය මාසයේ මට "
     "[[MEDICAL|වකුගඩු ගල්]] ඇති බව සොයාගත් අතර, මහනුවර ශික්ෂණ රෝහලේ මාසිකව පරීක්ෂාවට යා යුතුය. එබැවින් "
     "මහනුවරට ආසන්න පාසලකට ස්ථාන මාරුවක් ලබා දෙන මෙන් කාරුණිකව ඉල්ලා සිටිමි.\nමෙයට විශ්වාසී,\n"
     "[[NAME|එච්. එම්. සුජීවා කුමාරි]]\nජා.හැ.අ. අංකය [[NIC|{nic}]]"),
    ("si", "medical", "දයාගම සිංහල විද්‍යාලය", None,
     "ගරු අධ්‍යක්ෂතුමනි,\n2022 වසරේ සිට [[MEDICAL|කොඳු ඇටයේ තැටියක් ලිස්සා යාම]] නිසා මට දැඩි වේදනාවක් ඇත. "
     "දිනපතා පැය දෙකක් බස් රථයේ ගමන් කිරීම නතර කරන ලෙස වෛද්‍යවරයා උපදෙස් දී ඇත. ඒ අනුව නුවරඑළිය නගරයට "
     "ආසන්න පාසලකට මාරුවක් ඉල්ලමි.\n[[NAME|රංජිත් ගුණතිලක]]\nවිද්‍යා ගුරු, දයාගම සිංහල විද්‍යාලය\n"
     "දු.ක. [[PHONE|{phone}]]"),
    ("si", "medical", None, None,
     "ගරු මහත්මයාණෙනි,\nමගේ දියණිය [[NAME|නෙත්මි]] හට [[MEDICAL|අපස්මාර රෝගය]] ඇති බැවින් පේරාදෙණිය "
     "රෝහලේ ස්නායු සායනයට මසකට දෙවරක් රැගෙන යා යුතුය. වලපනේ සිට එම ගමන සඳහා සෑම වරම නිවාඩු දින දෙකක් ගත "
     "වේ. මහනුවර කලාපයේ පාසලකට මා මාරු කරන මෙන් ඉල්ලා සිටිමි.\nස්තූතියි,\n[[NAME|නිරෝෂා ජයවර්ධන]]"),
    ("si", "medical", "ගිනිගත්හේන ප්‍රාථමික විද්‍යාලය", None,
     "ස්ථාන මාරු ඉල්ලීම\nපසුගිය ජනවාරි මාසයේ මට [[MEDICAL|තයිරොයිඩ් සැත්කමක්]] සිදු කළ අතර දැනට "
     "[[MEDICAL|විකිරණ ප්‍රතිකාර]] ලබමින් සිටිමි. මා සේවය කරන ගිනිගත්හේන ප්‍රාථමික විද්‍යාලය නිවසේ සිට කි.මී. "
     "50ක් දුරින් පිහිටා ඇත. ලිපිනය: [[ADDRESS|34/B, ගුරුදෙණිය පාර, ගම්පොළ]].\n"
     "[[NAME|ඩබ්ලිව්. ඒ. මංජුලා වීරසිංහ]]\n[[PHONE|{phone}]]"),
    ("si", "medical", "ශ්‍රී රතනසාර කනිෂ්ඨ විද්‍යාලය", None,
     "ගරු කලාප අධ්‍යාපන අධ්‍යක්ෂතුමනි,\nමාස දෙකකට පෙර මට [[MEDICAL|ඩෙංගු උණ]] වැළඳී දින දහයක් රෝහල්ගතව සිටි "
     "අතර තවමත් පූර්ණ සුවය ලැබී නැත. ශ්‍රී රතනසාර කනිෂ්ඨ විද්‍යාලයට යාමට කඳු මාවතේ කි.මී. 3ක් පයින් යා යුතු "
     "බැවින් ප්‍රධාන මාර්ගයේ පාසලකට මාරුවක් ඉල්ලමි. අපගේ විදුහල්පති [[NAME|එස්. එම්. ආනන්ද හේරත්]] මහතාගේ "
     "නිර්දේශය ද අමුණා ඇත.\n[[NAME|ප්‍රියංකා රත්නායක]]"),
    ("si", "medical", None, 3,
     "මා [[MEDICAL|නිදන්ගත ඉරුවාරදය]] නිසා වසර තුනක සිට ප්‍රතිකාර ලබමි. උදෑසන ශීතලේ දිගු ගමන් කිරීමෙන් එය උග්‍ර "
     "වන බව ස්නායු වෛද්‍යවරයා පවසයි. ගිය වසරේ මට වෛද්‍ය නිවාඩු දින 22ක් ගැනීමට සිදු විය. කරුණාකර හඟුරන්කෙත "
     "නගරයේ පාසලකට මාරු කරන්න. පිළිතුරු [[EMAIL|dilhani.hk@example.com]] වෙත එවන්න.\n"
     "[[NAME|දිල්හානි කරුණාරත්න]]"),
    ("si", "medical", None, None,
     "ගරු මහත්මයාණෙනි,\nමගේ මව වන [[NAME|සෝමාවතී මැණිකේ]] පසුගිය මාසයේ "
     "[[MEDICAL|දණහිස් සන්ධි ප්‍රතිස්ථාපන සැත්කමකට]] භාජනය වූ අතර දිවා කාලයේ ඇයව තනිව තැබිය නොහැක. අපගේ "
     "පදිංචිය [[ADDRESS|අංක 56/1, පොලිස් පාර, නුවරඑළිය]] වේ. නුවරඑළිය නගරයේ පාසලකට මා මාරු කරන මෙන් ඉල්ලමි.\n"
     "[[NAME|ලක්මාලි මැණිකේ]]\n[[NIC|{nic}]]"),
    ("si", "medical", "ලිඳුල සිංහල මහා විද්‍යාලය", None,
     "මගේ සැමියා [[NAME|ලලිත් ප්‍රනාන්දු]] හට පසුගිය වසරේ [[MEDICAL|හෘදයාබාධයක්]] ඇති වූ අතර ඔහුට "
     "[[MEDICAL|අධි රුධිර පීඩනය]] ද ඇත. ඔහු නිතර කොළඹ ජාතික රෝහලේ සායනයට යා යුතු බැවින්, කොළඹට ආසන්න "
     "කලාපයක පාසලකට මා මාරු කරන මෙන් කාරුණිකව ඉල්ලා සිටිමි. වර්තමානයේ මා ලිඳුල සිංහල මහා විද්‍යාලයේ සේවය "
     "කරමි.\nමෙයට විශ්වාසී,\n[[NAME|ශ්‍යාමලී ප්‍රනාන්දු]]"),
    ("si", "medical", "ඩෙනිකේ ද්විතීයික විද්‍යාලය", None,
     "ගරු අධ්‍යක්ෂතුමනි,\nමම දැනට [[MEDICAL|මාස හයක ගැබිනියක්]] වන අතර දිගු ගමන් නොකරන ලෙස වෛද්‍යවරයා උපදෙස් "
     "දී ඇත. මා සේවය කරන ඩෙනිකේ ද්විතීයික විද්‍යාලයට යාමට බස් දෙකක් මාරු කළ යුතුය. ප්‍රසූත නිවාඩුව ආරම්භ වන "
     "තුරු නිවසට ආසන්න පාසලකට අනුයුක්ත කරන මෙන් ඉල්ලමි.\n[[NAME|සචිනි අමරසේකර]]\n[[PHONE|{phone}]]"),
    ("si", "medical", None, 12,
     "මට [[MEDICAL|රූමැටොයිඩ් ආතරයිටීස්]] ඇති බව 2021 දී හඳුනාගත් අතර, සීතල කාලගුණය නිසා තත්ත්වය උග්‍ර වේ. "
     "නුවරඑළිය කලාපයේ වසර 12ක් සේවය කළ මා, උණුසුම් ප්‍රදේශයක පාසලකට මාරු කරන ලෙස වෛද්‍ය වාර්තා සමඟ ඉල්ලා "
     "සිටිමි.\n[[NAME|සුසන්ත බණ්ඩාර හේරත්]]\nජා.හැ.අ. [[NIC|{nic}]]"),
    ("si", "spouse", "කොටඹේ මහා විද්‍යාලය", None,
     "ගරු කලාප අධ්‍යාපන අධ්‍යක්ෂතුමනි,\nමගේ බිරිඳ [[NAME|චාමිලා දිසානායක]] 2024 සිට මහනුවර ප්‍රාදේශීය ලේකම් "
     "කාර්යාලයේ සේවය කරයි. අපගේ කුඩා දරුවා ඇය සමඟ සිටින අතර මා සතියකට වරක් පමණක් නිවසට යමි. පවුල එකට ජීවත් "
     "වීමට හැකි වන පරිදි මහනුවර කලාපයේ පාසලකට මාරුවක් ඉල්ලමි.\n[[NAME|කසුන් දිසානායක]]\n"
     "කොටඹේ මහා විද්‍යාලය"),
    ("si", "spouse", None, None,
     "මගේ සැමියා කෝප්‍රල් [[NAME|ඉසුරු බණ්ඩාර]] දියතලාව හමුදා කඳවුරට අනුයුක්ත කර ඇත. අපගේ නිවස "
     "[[ADDRESS|'සිරිසෙවණ', බණ්ඩාරවෙල පාර, වැලිමඩ]] හි පිහිටා ඇත. වැලිමඩ කලාපයේ පාසලකට මා මාරු කරන මෙන් "
     "ඉල්ලා සිටිමි.\n[[NAME|ඉනෝකා බණ්ඩාර]]\n[[PHONE|{phone}]]"),
    ("si", "children_schooling", None, None,
     "ගරු මහත්මයාණෙනි,\nමගේ පුතා [[NAME|සෙනුත්]] මෙම වසරේ ශිෂ්‍යත්ව විභාගයෙන් සමත් වී මහනුවර පාසලකට ඇතුළත් "
     "විය. ඔහුව පාසලට රැගෙන යාමට නිවසේ වෙනත් කිසිවෙක් නැත. එබැවින් මහනුවර කලාපයේ පාසලකට මාරුවක් ලබා දෙන ලෙස "
     "ඉල්ලමි.\n[[NAME|ඩී. එම්. ගයාන් දිසානායක]]\n[[EMAIL|gayan.dm@example.org]]"),
    ("si", "children_schooling", "ජයබිම කනිෂ්ඨ විද්‍යාලය", None,
     "මගේ දරුවන් දෙදෙනා වන [[NAME|ඕෂධී]] සහ [[NAME|ඕවින්]] නුවරඑළිය නගරයේ පාසල්වල ඉගෙනුම ලබයි. මා දැනට "
     "සේවය කරන්නේ හඟුරන්කෙත කලාපයේ ජයබිම කනිෂ්ඨ විද්‍යාලයේ වන අතර උදේ 5.30ට නිවසින් පිටත් විය යුතුය. පාසල් "
     "නිම වූ පසු දරුවන් බලා ගැනීමට කිසිවෙකු නැති බැවින් නුවරඑළිය කලාපයට මාරුවක් ඉල්ලමි.\nමෙයට විශ්වාසී,\n"
     "[[NAME|රසිකා පතිරණ]]"),
    ("si", "hardship_service", "ගල්කඩවල විද්‍යාලය", 8,
     "ගරු අධ්‍යක්ෂතුමනි,\nමා අති දුෂ්කර පාසලක් ලෙස වර්ග කර ඇති ගල්කඩවල විද්‍යාලයේ වසර 8ක් අඛණ්ඩව සේවය කර "
     "ඇත. පාසලට යාමට දිනකට එක් බස් රථයක් පමණක් ඇති අතර වැසි කාලයේ මාර්ගය වැසී යයි. ස්ථාන මාරු චක්‍රලේඛය "
     "අනුව මා දැන් පහසු ප්‍රදේශයක පාසලකට මාරුවීමට සුදුසුකම් ලබා ඇත.\n[[NAME|ජී. ජී. නිශාන්ත ගමගේ]]\n"
     "[[NIC|{nic}]]\n[[PHONE|{phone}]]"),
    ("si", "hardship_service", "තන්නබොබිය පාසල", 5,
     "තන්නබොබිය පාසලේ වසර 5ක් සේවය කළ මා, දුෂ්කර සේවා කාලය සම්පූර්ණ කර ඇති බැවින් වලපනේ නගරයට ආසන්න පාසලකට "
     "මාරුවක් ඉල්ලමි. මෙම කාලය තුළ පාසලේ විභාග ප්‍රතිඵල ඉහළ නැංවීමට ද දායක විය. කරුණාකර මගේ ඉල්ලීම සලකා "
     "බලන්න.\n[[NAME|තිලිනි සඳමාලි]]\n[[EMAIL|thilini.sandamali@example.com]]"),
    ("si", "other", "ශ්‍රී ජෙම්ස් පීරිස් විද්‍යාලය", None,
     "ගරු කලාප අධ්‍යාපන අධ්‍යක්ෂතුමනි,\nමගේ දෙමාපියන් වයස්ගත වී නුවරඑළිය නගරයේ තනිව ජීවත් වෙති. ඔවුන් අසලින් "
     "සිටීමට හැකි වන පරිදි ශ්‍රී ජෙම්ස් පීරිස් විද්‍යාලයට හෝ නගරයේ වෙනත් පාසලකට මාරුවක් ඉල්ලමි. ඔවුන්ගේ ලිපිනය "
     "[[ADDRESS|'ශාන්ති', උඩපුස්සැල්ලාව පාර, නුවරඑළිය]] වේ.\n[[NAME|හර්ෂනී වික්‍රමසිංහ]]"),
    ("si", "other", "විද්‍යාචක්‍ර සිංහල විද්‍යාලය", 3,
     "ගරු මහත්මයාණෙනි,\nමා සංගීත විෂය සඳහා පුහුණුව ලැබූ ගුරුවරියක් වුවද, වර්තමාන පාසලේ වසර තුනක සිට පුරවැසි "
     "අධ්‍යාපනය උගන්වමි. විද්‍යාචක්‍ර සිංහල විද්‍යාලයේ සංගීත ගුරු පුරප්පාඩුවක් ඇති බැවින් එම පාසලට මාරුවක් "
     "ඉල්ලමි.\nස්තූතියි,\n[[NAME|උදේශිකා ජයසූරිය]]\n[[PHONE|{phone}]]"),
    ("si", "spouse", None, None,
     "මගේ බිරිඳ [[NAME|නදීකා සමරවීර]] ද ගුරුවරියක් වන අතර ඇය 2023 දී කුරුණෑගල කලාපයට මාරු විය. අපට වයස "
     "අවුරුදු තුනක දියණියක් සිටී. ගුරු යුවළක් ලෙස එකම කලාපයට මාරුවක් ලබා දෙන මෙන් ඉල්ලමි. අපගේ ලිපිනය: "
     "[[ADDRESS|අංක 19, වැව පාර, කුරුණෑගල]].\n[[NAME|ප්‍රසන්න සමරවීර]]\nජා.හැ.අ. [[NIC|{nic}]]"),
    ("si", "other", None, None,
     "සර්, මට ඉංග්‍රීසි මාධ්‍ය පන්ති උගන්වන්න පුළුවන් පාසලකට යන්න කැමතියි. දැන් ඉන්න ඉස්කෝලේ ඉංග්‍රීසි මාධ්‍ය "
     "පන්ති නැහැ. පුළුවන් නම් [[PHONE|{phone}]] අංකයට කෝල් එකක් දෙන්න. [[NAME|මධුෂා]]"),
    # ------------------------------------------------------------------ Tamil
    ("ta", "medical", "லிந்துலை தமிழ் வித்தியாலயம்", 9,
     "மதிப்புக்குரிய வலயக் கல்விப் பணிப்பாளர் அவர்களுக்கு,\nநான் லிந்துலை தமிழ் வித்தியாலயத்தில் 9 வருடங்களாகக் "
     "கடமையாற்றுகின்றேன். கடந்த மார்ச் மாதம் எனக்கு [[MEDICAL|சிறுநீரகக் கற்கள்]] இருப்பது கண்டறியப்பட்டது. கண்டி "
     "போதனா வைத்தியசாலையில் மாதந்தோறும் பரிசோதனைக்குச் செல்ல வேண்டியுள்ளதால், கண்டிக்கு அருகிலுள்ள பாடசாலைக்கு "
     "இடமாற்றம் வழங்குமாறு தயவுடன் கேட்டுக்கொள்கிறேன்.\nஇப்படிக்கு,\n[[NAME|செ. தர்ஷினி]]\n"
     "தே.அ.அ. இல. [[NIC|{nic}]]"),
    ("ta", "medical", "டன்கெல்ட் தமிழ் வித்தியாலயம்", None,
     "ஐயா,\n[[MEDICAL|முள்ளந்தண்டு வட்டு விலகல்]] காரணமாக நீண்ட நேரம் பேருந்தில் பயணம் செய்யக் கூடாது என "
     "வைத்தியர் அறிவுறுத்தியுள்ளார். தற்போது நான் கடமையாற்றும் டன்கெல்ட் தமிழ் வித்தியாலயத்திற்குச் செல்ல தினமும் "
     "இரண்டு மணி நேரம் பயணிக்க வேண்டியுள்ளது. எனவே ஹட்டன் நகரப் பாடசாலை ஒன்றுக்கு இடமாற்றம் தருமாறு "
     "கேட்டுக்கொள்கிறேன்.\n[[NAME|வி. சுதாகரன்]]\nதொ.பே. [[PHONE|{phone}]]"),
    ("ta", "medical", None, None,
     "எனது மகன் [[NAME|அகிலன்]] [[MEDICAL|வலிப்பு நோயால்]] பாதிக்கப்பட்டுள்ளார். அவரை மாதம் இருமுறை பேராதனை "
     "வைத்தியசாலையின் நரம்பியல் கிளினிக்கிற்கு அழைத்துச் செல்ல வேண்டும். ஒவ்வொரு முறையும் இரண்டு நாட்கள் விடுமுறை "
     "எடுக்க வேண்டியுள்ளது. கம்பளை வலயத்தில் உள்ள பாடசாலைக்கு என்னை இடமாற்றம் செய்யுமாறு வேண்டுகிறேன்.\n"
     "நன்றி,\n[[NAME|யோகேஸ்வரி கணேசன்]]"),
    ("ta", "medical", "கிளெங்கி தமிழ் வித்தியாலயம்", None,
     "கடந்த ஜனவரி மாதம் எனக்கு [[MEDICAL|தைராய்டு சத்திரசிகிச்சை]] செய்யப்பட்டது. தற்போதும் "
     "[[MEDICAL|கதிரியக்க அயடின் சிகிச்சை]] பெற்று வருகிறேன். என் கணவர் [[NAME|பாலசுப்பிரமணியம் ரவிசங்கர்]] "
     "பேராதனையில் பணிபுரிவதால், கம்பளைப் பகுதியில் உள்ள பாடசாலைக்கு மாற்றம் கிடைத்தால் சிகிச்சையைத் தொடர "
     "முடியும்.\n[[NAME|ர. கிருஷ்ணவேணி]]\nகிளெங்கி தமிழ் வித்தியாலயம்"),
    ("ta", "medical", "ரொப்கில் தமிழ் வித்தியாலயம்", None,
     "மதிப்புக்குரிய ஐயா,\nஇரண்டு மாதங்களுக்கு முன்னர் எனக்கு [[MEDICAL|டெங்கு காய்ச்சல்]] ஏற்பட்டு ஒரு வாரம் "
     "வைத்தியசாலையில் அனுமதிக்கப்பட்டிருந்தேன். இன்னும் முழுமையாகக் குணமடையவில்லை. ரொப்கில் தமிழ் "
     "வித்தியாலயத்திற்கு தோட்டப் பாதையில் 4 கி.மீ நடந்து செல்ல வேண்டியுள்ளது. எமது அதிபர் திரு. "
     "[[NAME|க. நவரத்தினம்]] அவர்களின் சிபாரிசுக் கடிதத்தையும் இணைத்துள்ளேன்.\n[[NAME|ஜெ. நிரோஷா]]"),
    ("ta", "medical", None, 3,
     "நான் கடந்த மூன்று வருடங்களாக [[MEDICAL|ஒற்றைத் தலைவலியால்]] அவதிப்படுகிறேன். அதிகாலைக் குளிரும் நீண்ட "
     "பயணமும் அதை அதிகரிப்பதாக நரம்பியல் வைத்தியர் கூறுகிறார். கடந்த ஆண்டு 20 நாட்கள் மருத்துவ விடுமுறை எடுக்க "
     "நேர்ந்தது. தயவுசெய்து நுவரெலியா நகரப் பாடசாலை ஒன்றுக்கு மாற்றம் தாருங்கள். பதிலை "
     "[[EMAIL|anusha.loga@example.org]] என்ற மின்னஞ்சலுக்கு அனுப்பவும்.\n[[NAME|அனுஷா லோகநாதன்]]"),
    ("ta", "medical", "தலவாக்கலை தமிழ் மகா வித்தியாலயம்", None,
     "ஐயா,\nஎன் தாயார் [[NAME|பொன்னம்மா]] கடந்த மாதம் [[MEDICAL|முழங்கால் மூட்டு மாற்று சத்திரசிகிச்சை]] "
     "செய்துகொண்டார். பகலில் அவரைத் தனியாக விட முடியாது. எங்கள் வீடு [[ADDRESS|இல. 23, கோவில் வீதி, தலவாக்கலை]] "
     "இல் உள்ளது. தலவாக்கலை தமிழ் மகா வித்தியாலயம் அல்லது அருகிலுள்ள பாடசாலைக்கு மாற்றம் தருமாறு "
     "கேட்டுக்கொள்கிறேன்.\n[[NAME|பா. ஜெயந்தி]]\n[[NIC|{nic}]]"),
    ("ta", "medical", "ஷனன் தமிழ் மகா வித்தியாலயம்", None,
     "என் கணவர் [[NAME|முருகையா செல்வராஜ்]] அவர்களுக்கு கடந்த ஆண்டு [[MEDICAL|பாரிசவாதம்]] ஏற்பட்டது. அவரால் "
     "தனியாக நடக்க முடியாது. நான் தற்போது ஷனன் தமிழ் மகா வித்தியாலயத்தில் கடமையாற்றுகிறேன். வீட்டுக்கு அருகில் "
     "உள்ள பாடசாலைக்கு மாற்றம் கிடைத்தால் அவரைக் கவனித்துக்கொள்ள முடியும். எங்கள் முகவரி: "
     "[[ADDRESS|கிளனுகி தோட்டம், மேற்பிரிவு, 6ஆம் இலக்க லயன், ஹட்டன்]].\n[[NAME|செ. புஷ்பராணி]]\n"
     "[[PHONE|{phone}]]"),
    ("ta", "medical", "கல்கந்தவத்தை தமிழ் வித்தியாலயம்", None,
     "மதிப்புக்குரிய பணிப்பாளர் அவர்களுக்கு,\nஎனக்கு கடந்த இரண்டு ஆண்டுகளில் இரண்டு முறை [[MEDICAL|கருச்சிதைவு]] "
     "ஏற்பட்டுள்ளது. நீண்ட தூரப் பயணத்தைத் தவிர்க்குமாறு மகப்பேற்று வைத்தியர் அறிவுறுத்தியுள்ளார். தற்போது நான் "
     "கடமையாற்றும் கல்கந்தவத்தை தமிழ் வித்தியாலயம் வீட்டிலிருந்து 30 கி.மீ தொலைவில் உள்ளது.\nஇப்படிக்கு,\n"
     "[[NAME|மதுமிதா கஜேந்திரன்]]\n[[PHONE|{phone}]]"),
    ("ta", "medical", "அல்-ஹிதாயா முஸ்லிம் கனிஷ்ட வித்தியாலயம்", None,
     "எனது பெயர் [[NAME|பாத்திமா ஸஹ்ரா]]. நான் அல்-ஹிதாயா முஸ்லிம் கனிஷ்ட வித்தியாலயத்தில் ஆசிரியையாகக் "
     "கடமையாற்றுகிறேன். என் மகள் [[NAME|ஆயிஷா]] [[MEDICAL|தலசீமியா]] நோயால் பாதிக்கப்பட்டுள்ளார், மூன்று "
     "வாரங்களுக்கு ஒருமுறை [[MEDICAL|இரத்தமாற்றம்]] செய்ய வேண்டும். கண்டி வைத்தியசாலைக்கு அருகில் உள்ள "
     "பாடசாலைக்கு மாற்றம் தரவும். தே.அ.அ: [[NIC|{nic}]]"),
    ("ta", "spouse", "ரதெல்ல தமிழ் வித்தியாலயம்", 7,
     "ஐயா,\nஎன் மனைவி [[NAME|கலைச்செல்வி]] பதுளை மாவட்டச் செயலகத்தில் கடமையாற்றுகிறார். நான் நுவரெலியா "
     "வலயத்தில் உள்ள ரதெல்ல தமிழ் வித்தியாலயத்தில் 7 ஆண்டுகளாகப் பணிபுரிகிறேன். குடும்பமாக ஒன்றாக வாழ பதுளை "
     "வலயப் பாடசாலைக்கு இடமாற்றம் தருமாறு கேட்டுக்கொள்கிறேன்.\n[[NAME|இ. விஜயகுமார்]]"),
    ("ta", "spouse", None, None,
     "என் கணவர் [[NAME|முஹம்மது இர்ஷாத்]] கம்பளையில் சிறு வர்த்தகம் செய்கிறார். எங்கள் வீடு "
     "[[ADDRESS|112/4, நாவலப்பிட்டி வீதி, கம்பளை]] இல் உள்ளது. திருமணத்திற்குப் பின் தினமும் 35 கி.மீ "
     "பயணிக்கிறேன். கம்பளை வலயத்தில் உள்ள முஸ்லிம் பாடசாலைக்கு மாற்றம் தரவும்.\n[[NAME|ரிஸ்வானா]]\n"
     "[[PHONE|{phone}]]"),
    ("ta", "children_schooling", "புண்டுலோயா தமிழ் மகா வித்தியாலயம்", None,
     "மதிப்புக்குரிய ஐயா,\nஎன் மகள் [[NAME|ஹரிணி]] அடுத்த ஆண்டு ஹட்டன் ஹைலண்ட்ஸ் கல்லூரியில் ஆறாம் வகுப்பில் சேர "
     "உள்ளார். நான் கொத்மலை வலயத்தில் உள்ள புண்டுலோயா தமிழ் மகா வித்தியாலயத்தில் கடமையாற்றுவதால் அவரைப் "
     "பாடசாலைக்கு அழைத்துச் செல்ல முடியாது. ஹட்டன் வலயத்தில் உள்ள ஏதேனும் தமிழ்மொழிப் பாடசாலைக்கு மாற்றம் "
     "தருமாறு வேண்டுகிறேன்.\n[[NAME|சி. லோகேஸ்வரன்]]\n[[EMAIL|loges.c@example.com]]"),
    ("ta", "children_schooling", "கோட்பெல் தமிழ் வித்தியாலயம்", None,
     "என் இரு பிள்ளைகளான [[NAME|நிவேதா]], [[NAME|நிதர்சன்]] ஆகியோர் நுவரெலியா நகரில் கல்வி கற்கின்றனர். நான் காலை "
     "5.30 மணிக்கு வீட்டிலிருந்து புறப்பட வேண்டியுள்ளதால் அவர்களைக் கவனிக்க யாரும் இல்லை. நுவரெலியா நகரப் பாடசாலை "
     "ஒன்றுக்கு இடமாற்றம் வழங்குமாறு கேட்டுக்கொள்கிறேன்.\nஇப்படிக்கு,\n[[NAME|ராஜேஸ்வரி சுப்பிரமணியம்]]\n"
     "கோட்பெல் தமிழ் வித்தியாலயம்"),
    ("ta", "hardship_service", "பெட்ரசோ தமிழ் வித்தியாலயம்", 8,
     "ஐயா,\nநான் மிகக் கஷ்டப் பிரதேசப் பாடசாலையாக வகைப்படுத்தப்பட்ட பெட்ரசோ தமிழ் வித்தியாலயத்தில் தொடர்ச்சியாக 8 "
     "ஆண்டுகள் சேவையாற்றியுள்ளேன். மதியம் 2 மணிக்குப் பின்னர் பேருந்து வசதி இல்லை. இடமாற்றச் சுற்றறிக்கையின்படி "
     "வசதியான பிரதேசத்திற்கு மாற்றம் பெற எனக்குத் தகுதி உண்டு.\nவிண்ணப்பதாரி: [[NAME|மு. தேவராஜா]], "
     "தே.அ.அ. [[NIC|{nic}]], தொ.பே. [[PHONE|{phone}]]"),
    ("ta", "hardship_service", "கின்க்ரா தமிழ் வித்தியாலயம்", 6,
     "கின்க்ரா தமிழ் வித்தியாலயத்தில் 6 வருடங்கள் சேவையாற்றிய நான், தினமும் 3 கி.மீ தோட்டப் பாதையில் நடந்தே "
     "பாடசாலை செல்கிறேன். 2023இல் நான் அனுப்பிய விண்ணப்பம் பரிசீலிக்கப்படவில்லை. இம்முறை எனது கஷ்டப் பிரதேச "
     "சேவையைக் கருத்தில் கொள்ளுமாறு வேண்டுகிறேன்.\n[[NAME|தி. கஜேந்திரன்]]\n[[EMAIL|kajendran.t@example.com]]"),
    ("ta", "other", "பார்க் தமிழ் வித்தியாலயம், கந்தப்பொளை", None,
     "மதிப்புக்குரிய வலயக் கல்விப் பணிப்பாளர் அவர்களுக்கு,\nஎனது பெற்றோர் வயதானவர்கள், நுவரெலியா நகரில் தனியாக "
     "வசிக்கின்றனர். அவர்களுக்கு அருகில் இருப்பதற்காக பார்க் தமிழ் வித்தியாலயம், கந்தப்பொளை அல்லது அருகிலுள்ள வேறு "
     "பாடசாலைக்கு மாற்றம் கோருகிறேன். அவர்களின் முகவரி: [[ADDRESS|15/2, பிரதான வீதி, கந்தப்பொளை]].\n"
     "[[NAME|கு. சுமதி]]"),
    ("ta", "other", "சென். அன்ட்ரூஸ் தமிழ் வித்தியாலயம்", 3,
     "ஐயா,\nநான் இசை பாடத்தில் பயிற்சி பெற்ற ஆசிரியர். ஆனால் தற்போதைய பாடசாலையில் மூன்று வருடங்களாக குடியியல் "
     "கல்வி கற்பிக்கிறேன். சென். அன்ட்ரூஸ் தமிழ் வித்தியாலயத்தில் இசை ஆசிரியர் வெற்றிடம் உள்ளதால் அங்கு மாற்றம் "
     "தருமாறு கேட்டுக்கொள்கிறேன்.\nநன்றி,\nதிருமதி [[NAME|சாந்தி ராமச்சந்திரன்]]\n[[PHONE|{phone}]]"),
    ("ta", "spouse", None, None,
     "என் கணவர் [[NAME|சுரேந்திரன் பெருமாள்]] கொழும்பில் உள்ள தனியார் நிறுவனத்தில் பணிபுரிகிறார். எங்கள் இரண்டு வயது "
     "மகனுடன் நான் தனியாக நுவரெலியாவில் இருக்கிறேன். கணவருடன் சேர்ந்து வாழ கொழும்பு அல்லது அவிசாவளை வலயத்தில் "
     "உள்ள பாடசாலைக்கு மாற்றம் தர வேண்டுகிறேன். முகவரி: [[ADDRESS|இல. 7, சந்தை வீதி, நுவரெலியா]].\n"
     "[[NAME|பெ. கவிதா]]"),
    ("ta", "other", "லோவர் கிரேனி தமிழ் வித்தியாலயம்", None,
     "ஐயா வணக்கம், நான் [[NAME|ரூபினி]], லோவர் கிரேனி தமிழ் வித்தியாலயம். ஆங்கில மொழிமூல வகுப்புகள் உள்ள "
     "பாடசாலைக்குப் போக விருப்பம். முடிந்தால் [[PHONE|{phone}]] இலக்கத்திற்கு அழைக்கவும்."),
    # ------------------------------------------------------------------ code-mixed (si/ta script + English, romanised)
    ("mixed", "medical", "Kotambe Maha Vidyalaya", None,
     "Sir, මම 2017 ඉඳන් Kotambe Maha Vidyalaya එකේ Maths උගන්නනවා. Last year ඉඳන් මට "
     "[[MEDICAL|rheumatoid arthritis]] තියෙනවා, උදේට cold එකේ travel කරන එක හරිම අමාරුයි. Kandy area එකේ school "
     "එකකට transfer එකක් දෙන්න පුළුවන්ද?\nThank you,\n[[NAME|Dilrukshi Senanayake]]\n[[PHONE|{phone}]]"),
    ("mixed", "medical", "Lindula Tamil Vidyalayam", 5,
     "Sir, நான் Lindula Tamil Vidyalayam-ல 5 years ஆக teach பண்றேன். என் wife [[NAME|Sumathi]]க்கு last month "
     "[[MEDICAL|gallbladder operation]] நடந்தது, அவங்களுக்கு daily help தேவை. Talawakele பக்கம் transfer கிடைச்சா "
     "ரொம்ப உதவியா இருக்கும். - [[NAME|Rajkumar]] [[PHONE|{phone}]]"),
    ("mixed", "medical", "Vidyananda Primary School", None,
     "Sir mama Hanguranketha zone eke Vidyananda Primary School eke guruwariyak. Mage duwa [[NAME|Methmi]]ta "
     "[[MEDICAL|autism]] thiyenawa, [[MEDICAL|speech therapy]] walata sathiyakata dewarak Kandy yanna one. Mahanuwara "
     "langa iskolayakata maru karanna puluwanda? [[NAME|Hasini Wijekoon]] [[PHONE|{phone}]]"),
    ("mixed", "medical", "Ambanalla School", None,
     "ගරු Director තුමනි, මට [[MEDICAL|hepatitis B]] diagnose කළා 2024 June. දැන් monthly [[MEDICAL|liver scan]] "
     "එකකට Colombo යන්න ඕන. Present school එක Ambanalla School, Walapane — Colombo යන්න පැය 6ක්. කරුණාකර "
     "Avissawella side එකේ school එකකට මාරු කරන්න. [[NAME|W. A. Ishara Lakmal]], NIC [[NIC|{nic}]]"),
    ("mixed", "medical", "Glasgow Tamil V.", None,
     "Respected Sir, எனக்கு [[MEDICAL|high BP]] மற்றும் [[MEDICAL|cholesterol]] பிரச்சினை இருக்கு. Daily 3 km "
     "steep road ஏறக்கூடாது என்று Doctor சொன்னார். Present school Glasgow Tamil V. க்கு அப்படித்தான் போகணும். "
     "Nuwara Eliya town school ஒன்றுக்கு transfer please. [[NAME|K. Ganeshamoorthy]], "
     "[[EMAIL|ganesh.k70@example.com]]"),
    ("mixed", "medical", "Galkadawala School", None,
     "Sir, මගේ wife [[NAME|Nethmini]] ට Colombo වල [[MEDICAL|IVF treatment]] එකක් කරනවා, ඒ නිසා appointments "
     "වලට මටත් එක්ක යන්න වෙනවා. Galkadawala School එකේ ඉඳන් ඒක කරන්න බෑ. Colombo zone එකට temporary "
     "attachment එකක් දෙන්න. [[NAME|Chathura Liyanage]] [[PHONE|{phone}]]"),
    ("mixed", "medical", "Fried Land Tamil V.", None,
     "Sir, naan Hatton zone la Fried Land Tamil V. la teacher. Enakku [[MEDICAL|TB]] irukku, innum 6 maasam "
     "marunthu edukkanum. Daily Dickoya hospital poganum, school la irunthu romba thooram. Dickoya pakkam school "
     "onnukku maatram tharungal. [[NAME|Selvi Murugan]] [[PHONE|{phone}]]"),
    ("mixed", "medical", None, None,
     "Dear Sir,\nමගේ අම්මා [[NAME|Kusumawathi]] ට [[MEDICAL|Parkinson's]] තියෙනවා, දවල්ට බලාගන්න කවුරුත් නෑ. "
     "අපි ඉන්නේ [[ADDRESS|No. 41, Hospital Road, Kandapola]]. Kandapola වල තියෙන school එකකට transfer එකක් "
     "ලැබුණොත් ගොඩක් උදව්වක්. [[NAME|Buddhika Rathnayake]]"),
    ("mixed", "medical", None, None,
     "Sir, என் son [[NAME|Kavin]]க்கு [[MEDICAL|hole in the heart]] இருக்கு, next year Lady Ridgeway-ல "
     "[[MEDICAL|open heart operation]] செய்யணும். அதுவரை monthly clinic போகணும். Colombo அல்லது Avissawella zone "
     "school ஒன்றுக்கு transfer கொடுங்க. [[NAME|Priya Ramasamy]] [[NIC|{nic}]]"),
    ("mixed", "medical", "Batagolla Pussadewa Secondary School", None,
     "Sir mata sports meet ekedi [[MEDICAL|ACL injury]] ekak una, dan [[MEDICAL|physio]] yanna one sathiyakata 3k. "
     "Batagolla Pussadewa Secondary School ekata bus 2k maru karanna one. Walapane town ekata langa school ekakata "
     "danna puluwanda? Thanks, [[NAME|Isuru Madhushanka]] [[EMAIL|isurum.pe@example.org]]"),
    ("mixed", "spouse", None, None,
     "Sir, මගේ husband [[NAME|Damith Kularatne]] ට Trincomalee Navy base එකට posting එකක් ආවා. අපේ baby ට "
     "අවුරුදු 2යි. Trinco zone එකේ school එකකට transfer එකක් හදලා දෙන්න පුළුවන්ද? Current address "
     "[[ADDRESS|112/A, Lake Road, Nuwara Eliya]]. [[NAME|Nirmala]] [[PHONE|{phone}]]"),
    ("mixed", "spouse", None, 4,
     "Sir, என் husband [[NAME|Kumaravel]] Colombo-ல garment factory-ல supervisor ஆக வேலை பார்க்கிறார். 4 years ஆக "
     "நாங்க separate ஆக இருக்கிறோம். Colombo North zone-ல ஒரு Tamil school-க்கு transfer கிடைக்குமா? Address: "
     "[[ADDRESS|Line room 14, Annfield Estate, Upper Division, Dickoya]]. [[NAME|K. Vimala]]"),
    ("mixed", "children_schooling", "Ginigathena P.V.", None,
     "Hello Sir, මගේ son [[NAME|Sandeep]] ට Grade 5 scholarship pass වෙලා Kandy වල school එකක් ලැබුණා. Daily drop "
     "කරන්න කෙනෙක් නෑ, මම Ginigathena P.V. එකේ ඉන්නේ. Kandy zone එකට transfer එකක් please. [[NAME|Nadeeka]] "
     "[[PHONE|{phone}]]"),
    ("mixed", "children_schooling", "Theivakande Tamil V.", None,
     "Sir, என் daughter [[NAME|Thivya]] இந்த year O/L exam எழுதுகிறாள். Tuition classes எல்லாம் Hatton town-ல தான். "
     "நான் Theivakande Tamil V.-ல இருப்பதால evening-ல அவளை pick up பண்ண முடியல. Hatton town school-க்கு transfer "
     "please. Mrs. [[NAME|Logini Prakash]]"),
    ("mixed", "hardship_service", "Yatimadura School", 7,
     "Sir, mama Yatimadura School eke avurudu 7k weda kala, eka very difficult school ekak. Dawasata eka bus ekai "
     "thiyenne. Circular eka anuwa mata dan transfer ekak ganna puluwan. Walapane town ekata maru karanna. "
     "[[NAME|Sameera Bandara Ekanayake]], NIC [[NIC|{nic}]]"),
    ("mixed", "hardship_service", "Lower Craney Tamil V.", 9,
     "Respected Sir, நான் Lower Craney Tamil V.-ல 9 years ஆக serve பண்ணியிருக்கேன், அது very difficult school. Rainy "
     "season-ல road close ஆகிடும். இந்த முறை என்னுடைய hardship service-ஐ consider பண்ணி Nuwara Eliya town school "
     "ஒன்றுக்கு transfer தாருங்கள். [[NAME|P. Sivanesan]] [[PHONE|{phone}]] [[EMAIL|sivanesan.p@example.com]]"),
    ("mixed", "other", "Sri Vajragnana M.V.", None,
     "Sir, මට English medium classes තියෙන school එකකට යන්න ඕන. මම English Literature graduate කෙනෙක්, දැන් "
     "ඉන්න Sri Vajragnana M.V. එකේ English medium නෑ. Nuwara Eliya Good Shepherd B.M.V. එකේ vacancy එකක් "
     "තියෙනවා කියලා ඇහුවා. [[NAME|Tharushi Gamage]] [[EMAIL|tharushi.g@example.com]]"),
    ("mixed", "other", "Gleneagles Tamil V.", None,
     "Vanakkam Sir, naan [[NAME|Muthulakshmi]], Gleneagles Tamil V. la Science teacher. Ennoda sontha ooru Badulla, "
     "amma appa angathan irukkanga. Badulla zone school onnukku transfer kidaikkuma? Ennoda address "
     "[[ADDRESS|45/1, Bazaar Street, Badulla]]. Number [[PHONE|{phone}]]"),
    ("mixed", "spouse", "Lindula Sinhala M.V.", None,
     "Director තුමනි, මගේ wife [[NAME|Hansika]] ත් teacher කෙනෙක්, එයා last year Kurunegala zone එකට transfer "
     "වුණා. අපි දෙන්නටම එකම zone එකක ඉන්න පුළුවන් නම් හොඳයි. මම දැන් Lindula Sinhala M.V. එකේ. ස්තූතියි, "
     "[[NAME|Ruwan Pathirana]], [[NIC|{nic}]]"),
    ("mixed", "children_schooling", "Kolapathna Tamil P.V.", None,
     "Sir, mage putha [[NAME|Ravindu]]ta Nuwara Eliya town eke school ekak labuna Grade 1 ta. Mama Kolapathna Tamil "
     "P.V. eke Sinhala uganwanne, gedara enakota 6 wenawa. Town ekata langa school ekakata maru karanna puluwanda? "
     "Address: [[ADDRESS|Pedro Estate Road, Kalukele, Nuwara Eliya]]. [[NAME|Shalika]] [[PHONE|{phone}]]"),
]


def fake_nic(rng: random.Random) -> str:
    """Old (9 digits + V/X) or new (12 digits) format, random; day-of-year field kept within the parsed range."""
    if rng.random() < 0.5:
        return f"{rng.randint(60, 99)}{rng.randint(1, 866):03d}{rng.randint(0, 9999):04d}{rng.choice('VX')}"
    return f"{rng.randint(1965, 2001)}{rng.randint(1, 866):03d}{rng.randint(0, 99999):05d}"


def fake_phone(rng: random.Random) -> str:
    d = f"{rng.choice(['70', '71', '72', '74', '75', '76', '77', '78'])}{rng.randint(0, 9999999):07d}"
    return rng.choice([f"0{d}", f"0{d[:2]} {d[2:5]} {d[5:]}", f"0{d[:2]}-{d[2:]}"])


def build(marked: str, values: dict[str, str]) -> tuple[str, list[dict]]:
    for k, v in values.items():
        marked = marked.replace("{" + k + "}", v)
    ents = [(m.group(1), m.group(2)) for m in MARK.finditer(marked)]
    text = MARK.sub(lambda m: m.group(2), marked)
    assert "[[" not in text and "]]" not in text and "{" not in text, text
    spans, cursor = [], 0
    for label, ent in ents:  # entities appear in text order; repeats are found one after another
        i = text.find(ent, cursor)
        assert i >= 0, (ent, text)
        assert text[i:i + len(ent)] == ent
        spans.append({"start": i, "end": i + len(ent), "label": label})
        cursor = i + len(ent)
    for a, b in zip(spans, spans[1:]):
        assert a["end"] <= b["start"], ("overlap", a, b, text)
    # Every occurrence of a labelled string must be labelled (or sit inside a labelled span).
    for _, ent in ents:
        start = 0
        while (i := text.find(ent, start)) >= 0:
            assert any(s["start"] <= i and i + len(ent) <= s["end"] for s in spans), ("unlabelled repeat", ent, text)
            start = i + 1
    return text, spans


def generate(seed: int = 2026) -> list[dict]:
    rng = random.Random(seed)
    counters: dict[str, int] = {}
    rows = []
    for lang, reason, school, years, marked in CASES:
        assert reason in REASONS, reason
        values = {"nic": fake_nic(rng), "phone": fake_phone(rng)}
        text, spans = build(marked, values)
        counters[lang] = counters.get(lang, 0) + 1
        rows.append({"text": text, "spans": spans, "reason_category": reason, "language": lang, "synthetic": True,
                     "heldout": True, "school": school, "years_at_station": years,
                     "id": f"h-{lang}-{counters[lang]:03d}"})
    return rows


def check_open_vocabulary(rows: list[dict]) -> None:
    """No gold MEDICAL span may contain a rule-layer term: the set measures what the rule lists cannot see."""
    sys.path.insert(0, str(REPO / "api"))
    from thula.intake.redact import MEDICAL_TERMS

    terms = [t.lower() for ts in MEDICAL_TERMS.values() for t in ts]
    for r in rows:
        for s in r["spans"]:
            if s["label"] == "MEDICAL":
                val = r["text"][s["start"]:s["end"]].lower()
                hit = [t for t in terms if t in val]
                assert not hit, (r["id"], val, hit)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    rows = generate(a.seed)
    check_open_vocabulary(rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    by_lang: dict[str, int] = {}
    by_label: dict[str, int] = {}
    for r in rows:
        by_lang[r["language"]] = by_lang.get(r["language"], 0) + 1
        for s in r["spans"]:
            by_label[s["label"]] = by_label.get(s["label"], 0) + 1
    print(f"wrote {len(rows)} SYNTHETIC held-out examples -> {a.out}")
    print("rows per language:", by_lang)
    print("gold spans per label:", by_label)


if __name__ == "__main__":
    main()
