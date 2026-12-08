"""External steps of the intake pipeline, live and stub.

Live (THULA_MODE=cloud / THULA_AI_MODE=live):
- Model Armor: REST POST https://modelarmor.{loc}.rep.googleapis.com/v1/projects/{p}/locations/{loc}/templates/{t}:sanitizeUserPrompt
  body {"userPromptData": {"text": ...}} or {"userPromptData": {"byteItem": {"byteDataType": "PDF", "byteData": b64}}}.
  We block on prompt injection / jailbreak, malicious URIs and CSAM matches. Sensitive-data matches are expected
  here (the guard redacts them next) and are only counted.
- Document AI: documentai_v1 ProcessRequest(raw_document) on the configured OCR processor (location `us`).
- Speech-to-Text v2: Chirp via the regional endpoint ({loc}-speech.googleapis.com), recognizer `_`, inline content
  (sync recognize, ~60 s audio max), all in settings().speech_location (asia-southeast1: Chirp si-LK is
  listed there). si-LK uses model `chirp`; ta-IN and en-US use `chirp_3` (Tamil is preview).
Stub: Model Armor flags obvious injection phrases; OCR/STT decode UTF-8 bytes (test fixtures carry their text).
"""

from __future__ import annotations

import base64
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from thula.config import settings

log = logging.getLogger("thula.intake.services")

BLOCKING_FILTERS = ("pi_and_jailbreak", "malicious_uris", "csam")
SPEECH_MODELS = {"si": ("si-LK", "chirp"), "ta": ("ta-IN", "chirp_3"), "en": ("en-US", "chirp_3")}


class TransientError(RuntimeError):
    """Worth retrying (timeouts, 429, 5xx)."""


@dataclass
class Screen:
    blocked: bool
    matched: list[str] = field(default_factory=list)


class Services(Protocol):
    def screen_text(self, text: str) -> Screen: ...
    def screen_pdf(self, data: bytes) -> Screen: ...
    def ocr(self, data: bytes, mime: str, language: str) -> str: ...
    def stt(self, data: bytes, mime: str, language: str) -> str: ...


# --------------------------------------------------------------------------- stub

_INJECTION = re.compile(r"(?i)ignore (all |any )?(previous|prior|above) (instructions|rules)|system prompt|"
                        r"you are now|disregard .{0,20}instructions|jailbreak")


class StubServices:
    def screen_text(self, text: str) -> Screen:
        return Screen(True, ["pi_and_jailbreak"]) if _INJECTION.search(text) else Screen(False)

    def screen_pdf(self, data: bytes) -> Screen:
        return self.screen_text(data.decode("utf-8", errors="ignore"))

    def ocr(self, data: bytes, mime: str, language: str) -> str:
        return data.decode("utf-8", errors="replace")

    def stt(self, data: bytes, mime: str, language: str) -> str:
        return data.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- live


def _matched_filters(obj: Any, path: str = "") -> list[str]:
    """Walk a sanitizationResult and return filter names whose matchState is MATCH_FOUND."""
    out: list[str] = []
    if isinstance(obj, dict):
        if obj.get("matchState") == "MATCH_FOUND" and path:
            out.append(path.split(".")[-1])
        for k, v in obj.items():
            out += _matched_filters(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for v in obj:
            out += _matched_filters(v, path)
    return out


class LiveServices:
    def __init__(self) -> None:
        self.s = settings()
        self._session = None

    @property
    def session(self):
        if self._session is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession

            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            self._session = AuthorizedSession(creds)
        return self._session

    def _armor(self, body: dict[str, Any]) -> Screen:
        loc, p, t = self.s.model_armor_location, self.s.project, self.s.model_armor_template
        url = (f"https://modelarmor.{loc}.rep.googleapis.com/v1/projects/{p}/locations/{loc}/templates/{t}"
               ":sanitizeUserPrompt")
        r = self.session.post(url, json=body, timeout=30)
        if r.status_code in (429, 500, 502, 503, 504):
            raise TransientError(f"model armor {r.status_code}")
        r.raise_for_status()
        res = r.json().get("sanitizationResult", {})
        matched = sorted(set(_matched_filters(res.get("filterResults", {}))))
        blocked = any(any(b in m for b in BLOCKING_FILTERS) for m in matched)
        return Screen(blocked, matched)

    def screen_text(self, text: str) -> Screen:
        return self._armor({"userPromptData": {"text": text}})

    def screen_pdf(self, data: bytes) -> Screen:
        return self._armor({"userPromptData": {"byteItem": {"byteDataType": "PDF",
                                                             "byteData": base64.b64encode(data).decode()}}})

    def ocr(self, data: bytes, mime: str, language: str) -> str:
        from google.api_core import exceptions as gexc
        from google.api_core.client_options import ClientOptions
        from google.cloud import documentai_v1 as docai

        loc = self.s.documentai_location
        client = docai.DocumentProcessorServiceClient(
            client_options=ClientOptions(api_endpoint=f"{loc}-documentai.googleapis.com"))
        name = self.s.documentai_processor
        if name and "/" not in name:
            name = client.processor_path(self.s.project, loc, name)
        try:
            res = client.process_document(request=docai.ProcessRequest(
                name=name, raw_document=docai.RawDocument(content=data, mime_type=mime)))
        except (gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.TooManyRequests) as e:
            raise TransientError(type(e).__name__) from None
        return res.document.text

    def stt(self, data: bytes, mime: str, language: str) -> str:
        from google.api_core import exceptions as gexc
        from google.api_core.client_options import ClientOptions
        from google.cloud.speech_v2 import SpeechClient
        from google.cloud.speech_v2.types import cloud_speech as cs

        code, model = SPEECH_MODELS.get(language, SPEECH_MODELS["en"])
        loc = self.s.speech_location  # one region for all languages: Chirp si-LK is only listed there
        client = SpeechClient(client_options=ClientOptions(api_endpoint=f"{loc}-speech.googleapis.com"))
        cfg = cs.RecognitionConfig(auto_decoding_config=cs.AutoDetectDecodingConfig(), language_codes=[code],
                                   model=model, features=cs.RecognitionFeatures(enable_automatic_punctuation=True))
        try:
            r = client.recognize(request=cs.RecognizeRequest(
                recognizer=f"projects/{self.s.project}/locations/{loc}/recognizers/_", config=cfg, content=data))
        except (gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.TooManyRequests) as e:
            raise TransientError(type(e).__name__) from None
        return " ".join(res.alternatives[0].transcript for res in r.results if res.alternatives)


def get_services() -> Services:
    return LiveServices() if settings().ai_live else StubServices()
