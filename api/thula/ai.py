"""One client for every Gemini / Google language-AI call, with a deterministic stub mode.

Live mode uses google-genai against Vertex AI (service-account auth, no API keys).
Stub mode (THULA_AI_MODE=stub, default when THULA_MODE=local) needs no network: modules register a stub
handler per `task`, embeddings are hashed bag-of-words vectors (so retrieval tests still mean something),
translation and TTS return marked placeholders. Every call is tagged with a `task` name for logs and eval.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import re
import struct
import threading
import time
import wave
from typing import Any, Callable

from thula.config import settings

log = logging.getLogger("thula.ai")

StubHandler = Callable[[str, dict[str, Any] | None], Any]
_STUBS: dict[str, StubHandler] = {}


def register_stub(task: str, fn: StubHandler) -> None:
    """Register what stub mode returns for a task: fn(prompt, schema) -> dict | str."""
    _STUBS[task] = fn


_CLIENT_LOCK = threading.Lock()


class AIError(RuntimeError):
    pass


class AI:
    def __init__(self) -> None:
        self.s = settings()
        self.live = self.s.ai_live
        self._client = None

    # ------------------------------------------------------------------ clients
    @property
    def client(self):
        # Locked: a client built and discarded by a racing thread closes its HTTP pool on garbage collection,
        # failing requests other threads are still sending ("client has been closed").
        with _CLIENT_LOCK:
            if self._client is None:
                from google import genai

                self._client = genai.Client(vertexai=True, project=self.s.project, location=self.s.gemini_location)
            return self._client

    # ------------------------------------------------------------------ generation
    def generate_json(self, task: str, prompt: str | list[Any], schema: dict[str, Any], *, system: str | None = None,
                      model: str | None = None, temperature: float = 0.0, retries: int = 2) -> Any:
        """Structured output validated by the model against a JSON Schema. Returns parsed JSON."""
        if not self.live:
            return self._stub(task, prompt, schema)
        from google.genai import types

        cfg = types.GenerateContentConfig(
            system_instruction=system, temperature=temperature,
            response_mime_type="application/json", response_json_schema=schema)
        last: Exception | None = None
        for attempt in range(retries + 1):
            t0 = time.perf_counter()
            try:
                r = self.client.models.generate_content(model=model or self.s.model_flash, contents=prompt, config=cfg)
                log.info("ai task=%s model=%s ms=%d", task, model or self.s.model_flash, (time.perf_counter() - t0) * 1000)
                return json.loads(r.text)
            except Exception as e:  # noqa: BLE001 - retried, then surfaced
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise AIError(f"{task}: {last}")

    def generate_text(self, task: str, prompt: str | list[Any], *, system: str | None = None,
                      model: str | None = None, temperature: float = 0.2) -> str:
        if not self.live:
            out = self._stub(task, prompt, None)
            return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        from google.genai import types

        r = self.client.models.generate_content(
            model=model or self.s.model_flash, contents=prompt,
            config=types.GenerateContentConfig(system_instruction=system, temperature=temperature))
        return r.text or ""

    def ocr_image(self, task: str, data: bytes, mime: str, language_hint: str) -> str:
        """Gemini reading a page image (compared against Document AI per language, project doc §5.2)."""
        if not self.live:
            return str(self._stub(task, f"<{mime} {len(data)} bytes {language_hint}>", None))
        from google.genai import types

        prompt = [types.Part.from_bytes(data=data, mime_type=mime),
                  f"Transcribe all text on this page exactly, in reading order. Language: {language_hint}. "
                  "Output plain Unicode text only. Do not translate, summarise or correct anything."]
        return self.generate_text(task, prompt, temperature=0.0)

    # ------------------------------------------------------------------ embeddings
    def embed(self, texts: list[str], *, task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        dim = self.s.embed_dim
        if not self.live:
            return [hashed_embedding(t, dim) for t in texts]
        from concurrent.futures import ThreadPoolExecutor

        from google.genai import types

        cfg = types.EmbedContentConfig(task_type=task_type, output_dimensionality=dim)
        client = self.client  # one client, created before the worker threads start

        # gemini-embedding-2 merges a list of contents into ONE embedding, so each text is its own request.
        def one(t: str) -> list[float]:
            r = client.models.embed_content(model=self.s.model_embed, contents=t, config=cfg)
            return _normalise(r.embeddings[0].values)

        with ThreadPoolExecutor(max_workers=8) as pool:
            out = list(pool.map(one, texts))
        if len(out) != len(texts):
            raise RuntimeError(f"embedding count mismatch: {len(out)} vectors for {len(texts)} texts")
        return out

    # ------------------------------------------------------------------ translation + speech
    def translate(self, texts: list[str], target: str, *, source: str | None = None,
                  glossary: str | None = None) -> list[str]:
        if not self.live:
            return [f"[{source or 'auto'}->{target}] {t}" for t in texts]
        from google.cloud import translate_v3 as tr

        c = tr.TranslationServiceClient()
        parent = f"projects/{self.s.project}/locations/{self.s.translation_location}"
        req: dict[str, Any] = {"parent": parent, "contents": texts, "target_language_code": target,
                               "mime_type": "text/plain"}
        if source:
            req["source_language_code"] = source
        if glossary and source:
            req["glossary_config"] = tr.TranslateTextGlossaryConfig(glossary=f"{parent}/glossaries/{glossary}")
        r = c.translate_text(request=req)
        items = r.glossary_translations if glossary and source and r.glossary_translations else r.translations
        return [t.translated_text for t in items]

    def tts(self, text: str, language: str) -> tuple[bytes, str]:
        """Returns (audio bytes, mime). Gemini-TTS; Sinhala is preview (project doc §5.2)."""
        if not self.live:
            return silent_wav(0.5), "audio/wav"
        from google.cloud import texttospeech as tts

        lang = {"si": "si-LK", "ta": "ta-IN", "en": "en-US"}.get(language, language)
        c = tts.TextToSpeechClient()
        r = c.synthesize_speech(
            input=tts.SynthesisInput(text=text),
            voice=tts.VoiceSelectionParams(language_code=lang, name="Kore", model_name=self.s.model_tts),
            audio_config=tts.AudioConfig(audio_encoding=tts.AudioEncoding.MP3))
        return r.audio_content, "audio/mpeg"

    # ------------------------------------------------------------------ stub
    def _stub(self, task: str, prompt: Any, schema: dict[str, Any] | None) -> Any:
        fn = _STUBS.get(task)
        if fn is None:
            raise AIError(f"stub mode: no stub registered for task '{task}' (set THULA_AI_MODE=live to call Gemini)")
        return fn(prompt if isinstance(prompt, str) else json.dumps([str(p) for p in prompt]), schema)


_TOKEN = re.compile(r"[\w඀-෿஀-௿]+", re.UNICODE)


def hashed_embedding(text: str, dim: int = 768) -> list[float]:
    """Deterministic bag-of-words hashing vector: a stand-in for real embeddings in stub mode."""
    v = [0.0] * dim
    for tok in _TOKEN.findall(text.lower()):
        h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
        v[h % dim] += 1.0 if (h >> 32) & 1 else -1.0
    return _normalise(v)


def _normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else list(v)


def silent_wav(seconds: float, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(seconds * rate))
    return buf.getvalue()


_ai: AI | None = None


def get_ai() -> AI:
    global _ai
    if _ai is None:
        _ai = AI()
    return _ai


def set_ai(ai: AI) -> None:
    global _ai
    _ai = ai
