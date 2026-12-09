"""Rule layer: Sri Lankan NIC / phone / email patterns, merging, and no raw values in outputs."""

import pytest

from thula.intake.redact import NIC_NEW, NIC_OLD, PHONE, Span, classify_reason_keywords, merge_spans, redact


@pytest.mark.parametrize("s", ["851234567V", "851234567v", "905501234X", "NIC:851234567V.", "(851234567V)"])
def test_old_nic_matches(s):
    assert NIC_OLD.search(s)


@pytest.mark.parametrize("s", ["8512345678V", "85123456V", "A851234567V", "851234567VX", "859234567V"])
def test_old_nic_rejects(s):
    # 10 digits, 8 digits, glued to letters, or day-of-year digit 9 (impossible: max 866)
    assert not NIC_OLD.search(s)


@pytest.mark.parametrize("s", ["198512345678", "200150612345", "NIC 199036612345."])
def test_new_nic_matches(s):
    assert NIC_NEW.search(s)


@pytest.mark.parametrize("s", ["185012345678", "1985123456789", "19851234567", "198592345678"])
def test_new_nic_rejects(s):
    assert not NIC_NEW.search(s)


@pytest.mark.parametrize("s", ["0771234567", "077 123 4567", "077-123-4567", "+94 77 123 4567", "+94771234567",
                               "0094771234567", "081 222 3344", "Call 0712345678."])
def test_phone_matches(s):
    m = PHONE.search(s)
    assert m and sum(ch.isdigit() for ch in m.group()) >= 10


@pytest.mark.parametrize("s", ["12345", "077123456", "1077 123 4567", "2024-12-08", "Rs. 25,000"])
def test_phone_rejects(s):
    assert not PHONE.search(s)


def test_new_nic_is_not_split_into_a_phone():
    r = redact("ID 199036612345 thanks", use_guard=False)
    assert r.counts["NIC"] == 1 and r.counts["PHONE"] == 0
    assert r.text == "ID [NIC] thanks"


def test_merge_keeps_highest_priority_label():
    assert merge_spans([Span(0, 10, "NAME"), Span(5, 15, "NIC")]) == [Span(0, 15, "NIC")]
    assert merge_spans([Span(0, 3, "NAME"), Span(4, 6, "PHONE")]) == [Span(0, 3, "NAME"), Span(4, 6, "PHONE")]


RAW = ("My name is Kumari Silva. NIC 851234567V, new NIC 198512345678, phone +94 77 123 4567, "
       "email kumari.silva@example.com. I live at No. 12, Lake Road, Hatton. I have diabetes. "
       "Please transfer me to Walapane Maha Vidyalaya.")
SECRETS = ["Kumari Silva", "851234567V", "198512345678", "123 4567", "kumari.silva@example.com", "Lake Road",
           "diabetes"]


def test_redaction_removes_every_raw_value_and_keeps_school():
    r = redact(RAW, "en", use_guard=False)
    for secret in SECRETS:
        assert secret not in r.text
        assert secret not in str(r.public())
        assert secret not in repr(r)  # spans are excluded from repr; text is redacted
    assert "Walapane Maha Vidyalaya" in r.text  # school names are not personal data
    assert r.counts == {"NIC": 2, "PHONE": 1, "EMAIL": 1, "NAME": 1, "ADDRESS": 1, "MEDICAL": 1}
    assert r.reason_category == "medical" and r.guard == "disabled"


def test_sinhala_and_tamil_self_introductions():
    si = redact("මගේ නම කුමාරි සිල්වා. මට දියවැඩියා ඇත.", "si", use_guard=False)
    assert "කුමාරි" not in si.text and "දියවැඩියා" not in si.text and si.counts["NAME"] == 1
    ta = redact("என் பெயர் கவிதா ராஜன். என் கணவர் ஹட்டனில் பணிபுரிகிறார்.", "ta", use_guard=False)
    assert "கவிதா" not in ta.text and ta.reason_category == "spouse"


def test_reason_keywords():
    assert classify_reason_keywords("My wife works in Kandy") == "spouse"
    assert classify_reason_keywords("මගේ දරුවන් පාසල් යයි") == "children_schooling"
    assert classify_reason_keywords("I like the weather there") == "other"


def test_unreachable_guard_falls_back_without_leaking(caplog):
    r = redact(RAW, "en", guard_url="http://127.0.0.1:9")  # nothing listens on port 9
    assert r.guard == "fallback"
    for secret in SECRETS:
        assert secret not in r.text
        assert secret not in caplog.text


def test_guard_model_fallback_is_reported_as_fallback(monkeypatch):
    """Seen live: the guard service answered with model "fallback:rules" (Gemma timed out) and the job said "used"."""
    from thula.intake import redact as R

    def answer(model, reason):
        return lambda text, language, url, timeout=90.0: {"spans": [], "reason_category": reason, "model": model}

    monkeypatch.setattr(R, "call_guard", answer("fallback:rules", "spouse"))
    r = redact(RAW, "en", guard_url="https://guard.example")
    assert (r.guard, r.model, r.reason_source) == ("fallback", "fallback:rules", "keywords")
    monkeypatch.setattr(R, "call_guard", answer("gemma4:e4b", "spouse"))
    r = redact(RAW, "en", guard_url="https://guard.example")
    assert (r.guard, r.model, r.reason_source, r.reason_category) == ("used", "gemma4:e4b", "guard", "spouse")
