"""Live embedding path: gemini-embedding-2 merges a list of contents into one vector, so AI.embed must send
one request per text and return exactly one vector per text (regression: 37 clauses were indexed as 1)."""

from types import SimpleNamespace

import pytest

from thula.ai import AI


class _MergingClient:
    """Behaves like gemini-embedding-2: any list of contents comes back as ONE embedding."""

    def __init__(self) -> None:
        self.calls: list[object] = []
        self.models = self

    def embed_content(self, *, model, contents, config):  # noqa: ARG002
        self.calls.append(contents)
        text = contents if isinstance(contents, str) else " ".join(contents)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[float(len(text)), 1.0, 0.0])])


@pytest.fixture
def live_ai(monkeypatch):
    ai = AI()
    client = _MergingClient()
    monkeypatch.setattr(ai, "live", True, raising=False)
    ai._client = client
    return ai, client


def test_one_vector_per_text(live_ai):
    ai, client = live_ai
    texts = [f"clause {i}" + "x" * i for i in range(37)]
    vectors = ai.embed(texts)
    assert len(vectors) == 37
    assert all(isinstance(c, str) for c in client.calls), "each request must carry a single text"
    assert len({tuple(v) for v in vectors}) == 37


def test_client_created_once_under_concurrency(monkeypatch):
    """Cloud Run starts with no client: worker threads must share one, not race to build several
    (a discarded google-genai client closes its HTTP pool and breaks in-flight requests)."""
    import google.genai as genai

    made: list[_MergingClient] = []

    def factory(**_kw):
        c = _MergingClient()
        made.append(c)
        return c

    monkeypatch.setattr(genai, "Client", factory)
    ai = AI()
    monkeypatch.setattr(ai, "live", True, raising=False)
    vectors = ai.embed([f"school {i}" + "y" * i for i in range(60)])
    assert len(vectors) == 60
    assert len(made) == 1
