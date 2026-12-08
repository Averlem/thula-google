"""CloudEvent parsing (binary + structured) and upload path conventions."""

import json

import pytest

from thula.intake.events import FINALIZED, BadEvent, parse_event

DATA = {"bucket": "thula-averlem-uploads", "name": "uploads/T00042/j0123456789abcdef01234567/form.jpg",
        "generation": "1733650000000001", "contentType": "image/jpeg", "metadata": {"language": "ta"}}


def test_binary_mode():
    h = {"ce-id": "e1", "ce-type": FINALIZED, "ce-source": "//storage.googleapis.com/projects/_/buckets/b",
         "Content-Type": "application/json"}
    ev = parse_event(h, json.dumps(DATA).encode())
    assert (ev.bucket, ev.generation, ev.content_type, ev.metadata["language"]) == (
        "thula-averlem-uploads", "1733650000000001", "image/jpeg", "ta")
    assert ev.upload_ids() == ("T00042", "j0123456789abcdef01234567")
    assert ev.key.endswith("form.jpg#1733650000000001")


def test_structured_mode_and_string_data():
    body = {"specversion": "1.0", "id": "e2", "type": FINALIZED, "source": "x", "data": DATA}
    ev = parse_event({"content-type": "application/cloudevents+json"}, json.dumps(body).encode())
    assert ev.id == "e2" and ev.name == DATA["name"]
    body["data"] = json.dumps(DATA)
    assert parse_event({"content-type": "application/cloudevents+json; charset=utf-8"},
                       json.dumps(body).encode()).bucket == DATA["bucket"]


@pytest.mark.parametrize("headers,body", [
    ({}, b"{}"),                                                     # not a CloudEvent
    ({"ce-type": "google.cloud.storage.object.v1.deleted"}, b'{"bucket":"b","name":"n"}'),
    ({"ce-type": FINALIZED}, b"not json"),
    ({"ce-type": FINALIZED}, b'{"bucket":"b"}'),                     # no name
])
def test_bad_events(headers, body):
    with pytest.raises(BadEvent):
        parse_event(headers, body)


def test_objects_outside_uploads_have_no_ids():
    ev = parse_event({"ce-type": FINALIZED}, json.dumps(dict(DATA, name="circulars/x.pdf")).encode())
    assert ev.upload_ids() is None
    ev = parse_event({"ce-type": FINALIZED}, json.dumps(dict(DATA, name="uploads/../j1/x")).encode())
    assert ev.upload_ids() is None
