"""Embedding 的顺序、完整回退及故障语义；不联网、不加载真实模型。"""

from types import SimpleNamespace

import pytest

from core import embeddings
from core.embeddings.settings import EmbeddingError, EmbeddingSettings


def vector(position=0):
    return [1.0 if i == position else 0.0 for i in range(1024)]


@pytest.fixture
def settings():
    return EmbeddingSettings("fake-key", "https://example.invalid/v1", "BAAI/bge-m3",
                             1, 2, "cached-bge", "cpu", 2)


def test_api_orders_by_response_index_and_batches(monkeypatch, settings):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["max_retries"] == 0
            self.embeddings = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, model, input):
            calls.append(input)
            return SimpleNamespace(data=[SimpleNamespace(index=i, embedding=vector(int(input[i])))
                                         for i in reversed(range(len(input)))])

    monkeypatch.setattr(embeddings, "OpenAI", Client)
    assert embeddings._embed_api(["0", "1", "2"], settings) == [vector(0), vector(1), vector(2)]
    assert calls == [["0", "1"], ["2"]]


def test_partial_api_failure_reembeds_entire_input(monkeypatch, settings, caplog):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            self.embeddings = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, model, input):
            calls.append(input)
            if len(calls) == 2:
                raise TimeoutError("fake-secret-and-private-question")
            return SimpleNamespace(data=[SimpleNamespace(index=i, embedding=vector(0))
                                         for i in range(len(input))])

    local_calls = []
    monkeypatch.setattr(embeddings, "OpenAI", Client)
    monkeypatch.setattr(EmbeddingSettings, "from_env", lambda: settings)
    monkeypatch.setattr(embeddings, "_embed_local", lambda texts, _: (
        local_calls.append(texts) or [vector(1)] * len(texts)))
    assert embeddings.embed_texts(["a", "b", "c"]) == [vector(1)] * 3
    assert local_calls == [["a", "b", "c"]]
    assert "fake-secret-and-private-question" not in caplog.text


def test_api_success_does_not_load_local(monkeypatch):
    monkeypatch.setattr(embeddings, "_embed_api", lambda texts, _: [vector()] * len(texts))
    monkeypatch.setattr(embeddings, "_embed_local", lambda *_: pytest.fail("local called"))
    assert len(embeddings.embed_texts(["question"])) == 1


def test_bad_api_response_also_falls_back(monkeypatch):
    monkeypatch.setattr(embeddings, "_embed_api", lambda *_: [[0.0]])
    monkeypatch.setattr(embeddings, "_embed_local", lambda *_: [vector()])
    assert embeddings.embed_texts(["question"]) == [vector()]


def test_both_backends_fail_with_safe_error(monkeypatch, caplog):
    def fail(*args):
        raise FileNotFoundError("sensitive-path")

    monkeypatch.setenv("SILICONFLOW_API_KEY", "")
    monkeypatch.setattr(embeddings, "_embed_local", fail)
    with pytest.raises(EmbeddingError) as caught:
        embeddings.embed_texts(["private query"])
    assert caught.value.code == "unavailable" and caught.value.retryable
    assert "sensitive-path" not in str(caught.value) + caplog.text


@pytest.mark.parametrize("texts", [None, "text", [" "], [123]])
def test_invalid_input_does_not_call_backends(monkeypatch, texts):
    monkeypatch.setattr(embeddings, "_embed_api", lambda *_: pytest.fail("API called"))
    with pytest.raises(EmbeddingError, match="texts"):
        embeddings.embed_texts(texts)


def test_empty_input_needs_no_configuration(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_TIMEOUT", "bad")
    assert embeddings.embed_texts([]) == []


@pytest.mark.parametrize("vectors", [[[0.0] * 1024], [[float("nan")] * 1024], [[1.0]], []])
def test_invalid_vectors_are_rejected(vectors):
    with pytest.raises(EmbeddingError):
        embeddings._validate_vectors(vectors, 1)


def test_local_model_does_not_silently_truncate(monkeypatch, settings):
    model = SimpleNamespace(tokenizer=lambda *a, **kw: {"input_ids": [[1] * 8193]})
    monkeypatch.setattr(embeddings, "_load_local_model", lambda *_: model)
    with pytest.raises(EmbeddingError) as caught:
        embeddings._embed_local(["long text"], settings)
    assert caught.value.code == "invalid_input"


def test_local_dense_vectors_are_normalized(monkeypatch, settings):
    model = SimpleNamespace(
        tokenizer=lambda *a, **kw: {"input_ids": [[1, 2]]},
        encode=lambda *a, **kw: [[2.0] + [0.0] * 1023],
    )
    monkeypatch.setattr(embeddings, "_load_local_model", lambda *_: model)
    assert embeddings._embed_local(["text"], settings) == [vector()]


@pytest.mark.parametrize("name,value", [("EMBEDDING_API_TIMEOUT", "nan"),
                                      ("EMBEDDING_API_BATCH_SIZE", "0"),
                                      ("EMBEDDING_API_MODEL", "another-model")])
def test_invalid_configuration_fails_before_embedding(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(EmbeddingError) as caught:
        EmbeddingSettings.from_env()
    assert caught.value.code == "invalid_config"
