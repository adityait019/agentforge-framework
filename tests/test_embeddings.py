import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentforge import ConfigurationError, EmbeddingConfig, EmbeddingError, HashEmbedder
from agentforge.embeddings import BaseEmbedder
from agentforge.embeddings.litellm_embedder import LiteLlmEmbedder
from agentforge.embeddings.ollama import OllamaEmbedder
from agentforge.embeddings.sentence_transformers_embedder import SentenceTransformerEmbedder
from agentforge.memory import cosine


class Spy(BaseEmbedder):
    """Records how the base class calls a provider."""

    def __init__(self, vectors=None, dims=3):
        self.calls, self.model_name, self._dimensions, self._vectors = [], "spy", None, vectors
        self._dims = dims

    async def _embed(self, texts):
        self.calls.append(list(texts))
        return (
            self._vectors(texts)
            if self._vectors
            else [[float(len(t)), 1.0, 2.0][: self._dims] for t in texts]
        )


# ---- BaseEmbedder behaviour shared by every provider -------------------------------------------------


async def test_batching_prefixes_and_normalisation():
    e = Spy()
    e.batch_size, e.document_prefix, e.query_prefix = 2, "doc: ", "query: "
    out = await e.embed_documents(["a", "bb", "ccc", "dddd", "eeeee"])
    assert [len(c) for c in e.calls] == [2, 2, 1]  # 5 texts in batches of 2
    assert e.calls[0] == ["doc: a", "doc: bb"]  # prefix applied
    assert all(math.isclose(math.sqrt(sum(x * x for x in v)), 1.0) for v in out)
    await e.embed_query("hello")
    assert e.calls[-1] == ["query: hello"]
    assert await e.dimensions() == 3
    assert await e.embed_documents([]) == []


async def test_normalisation_can_be_switched_off():
    e = Spy()
    e.normalize = False
    assert (await e.embed_query("abc"))[0] == 3.0


async def test_bad_provider_output_is_caught_with_a_clear_message():
    with pytest.raises(EmbeddingError, match="empty text"):
        await Spy().embed_documents(["fine", "   "])
    with pytest.raises(EmbeddingError, match="sent 2 texts, got 1"):
        await Spy(vectors=lambda ts: [[1.0]]).embed_documents(["a", "b"])
    with pytest.raises(EmbeddingError, match="non-finite"):
        await Spy(vectors=lambda ts: [[float("nan"), 1.0] for _ in ts]).embed_query("a")
    with pytest.raises(EmbeddingError, match="empty or non-finite"):
        await Spy(vectors=lambda ts: [[] for _ in ts]).embed_query("a")
    e = Spy()
    e._dimensions = 5  # configured to 5, model returns 3
    with pytest.raises(EmbeddingError, match="3-dimensional.*5 were expected"):
        await e.embed_query("a")


# ---- the offline embedder -------------------------------------------------------------------------------


async def test_hash_embedder_is_deterministic_and_rewards_shared_words():
    e = HashEmbedder(128)
    a1, a2 = await e.embed_documents(["a large pizza please"] * 2)
    assert a1 == a2 and await e.dimensions() == 128 and e.model_name == "hash-bow-128"
    q = await e.embed_query("large pizza")
    close = (await e.embed_documents(["a large pizza please"]))[0]
    far = (await e.embed_documents(["where is my delivery"]))[0]
    assert cosine(q, close) > 0.5 > cosine(q, far)
    assert abs(cosine(q, q) - 1.0) < 1e-9
    assert (await e.embed_query("LARGE Pizza")) == q  # case-insensitive


# ---- Ollama: a real HTTP server on localhost ------------------------------------------------------------------


@pytest.fixture
def ollama():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            if self.path != "/api/embed":
                return self._send(404, {"error": "page not found"})
            if body["model"] == "missing-model":
                return self._send(404, {"error": 'model "missing-model" not found, try pulling it first'})
            if body["model"] == "broken":
                return self._send(500, {"error": "out of memory"})
            if body["model"] == "old-server":
                return self._send(200, {"embedding": [1.0]})  # a pre-0.3 style reply
            self._send(
                200, {"embeddings": [[float(len(t)), float(t.count(" ")), 1.0, 0.5] for t in body["input"]]}
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


async def test_ollama_embeds_in_batches_over_real_http(ollama):
    base, seen = ollama
    e = OllamaEmbedder("mxbai-embed-large:latest", api_base=base)
    e.batch_size, e.document_prefix = 2, "search_document: "
    vecs = await e.embed_documents(["one", "two words", "three"])
    assert len(vecs) == 3 and await e.dimensions() == 4
    assert [len(b["input"]) for _, b in seen] == [2, 1]
    assert seen[0][1] == {
        "model": "mxbai-embed-large:latest",
        "input": ["search_document: one", "search_document: two words"],
    }
    await e.aclose()


async def test_ollama_errors_tell_you_what_to_do(ollama):
    base, _ = ollama
    with pytest.raises(EmbeddingError, match="ollama pull missing-model"):
        await OllamaEmbedder("missing-model", api_base=base).embed_query("x")
    with pytest.raises(EmbeddingError, match="500.*out of memory"):
        await OllamaEmbedder("broken", api_base=base).embed_query("x")
    with pytest.raises(EmbeddingError, match="Ollama 0.3 or newer"):
        await OllamaEmbedder("old-server", api_base=base).embed_query("x")
    with pytest.raises(EmbeddingError, match="Is it running"):
        await OllamaEmbedder("m", api_base="http://127.0.0.1:1").embed_query("x")  # nothing listens there


async def test_ollama_default_address_and_configured_dimensions(ollama):
    base, _ = ollama
    assert OllamaEmbedder("m")._base == "http://localhost:11434"
    e = OllamaEmbedder("m", api_base=base + "/", dimensions=99)  # trailing slash tolerated
    with pytest.raises(EmbeddingError, match="4-dimensional.*99 were expected"):
        await e.embed_query("x")


# ---- HuggingFace (sentence-transformers) ---------------------------------------------------------------------------


class FakeSentenceModel:
    def __init__(self):
        self.encoded = []

    def get_sentence_embedding_dimension(self):
        return 3

    def encode(self, texts, show_progress_bar=False):
        self.encoded.append(list(texts))
        return [[float(i + 1), 0.5, 0.25] for i, _ in enumerate(texts)]


async def test_sentence_transformers_loads_lazily_once_and_reports_dimensions():
    loads = []
    model = FakeSentenceModel()

    def loader(name, device):
        loads.append((name, device))
        return model

    e = SentenceTransformerEmbedder("BAAI/bge-small-en-v1.5", device="cpu", loader=loader)
    assert loads == []  # nothing happens at construction
    assert await e.dimensions() == 3 and loads == [("BAAI/bge-small-en-v1.5", "cpu")]
    vecs = await e.embed_documents(["a", "b"])
    await e.embed_query("c")
    assert len(vecs) == 2 and len(loads) == 1 and model.encoded == [["a", "b"], ["c"]]


async def test_sentence_transformers_failures_are_explained(monkeypatch):
    import sys

    def broken(name, device):
        raise OSError("no internet and no cached copy")

    with pytest.raises(EmbeddingError, match="could not load 'x/y'.*no internet"):
        await SentenceTransformerEmbedder("x/y", loader=broken).embed_query("q")

    class Exploding(FakeSentenceModel):
        def encode(self, texts, show_progress_bar=False):
            raise RuntimeError("CUDA out of memory")

    with pytest.raises(EmbeddingError, match="CUDA out of memory"):
        await SentenceTransformerEmbedder("m", loader=lambda n, d: Exploding()).embed_query("q")
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    with pytest.raises(ConfigurationError, match="pip install sentence-transformers"):
        SentenceTransformerEmbedder("m")._load()


# ---- cloud, through LiteLLM -----------------------------------------------------------------------------------------------


async def test_litellm_embedder_sorts_by_index_and_forwards_settings():
    seen = {}

    async def fake(**kw):
        seen.update(kw)
        return {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]}

    e = LiteLlmEmbedder(
        "cohere/embed-english-v3.0",
        api_key="k",
        api_base="https://x",
        timeout_sec=9,
        extra={"input_type": "search_document"},
        embed_fn=fake,
    )
    e.normalize = False
    assert await e.embed_documents(["first", "second"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert seen["model"] == "cohere/embed-english-v3.0" and seen["input"] == ["first", "second"]
    assert (seen["api_key"], seen["api_base"], seen["timeout"], seen["input_type"]) == (
        "k",
        "https://x",
        9,
        "search_document",
    )


async def test_litellm_embedder_object_responses_and_errors():
    from types import SimpleNamespace as NS

    async def objects(**kw):
        return NS(data=[NS(index=0, embedding=[3.0, 4.0])])

    assert await LiteLlmEmbedder("m", embed_fn=objects).embed_query("x") == [0.6, 0.8]  # normalised

    async def fails(**kw):
        raise TimeoutError("slow")

    async def empty(**kw):
        return {"data": []}

    with pytest.raises(EmbeddingError, match="TimeoutError from m"):
        await LiteLlmEmbedder("m", embed_fn=fails).embed_query("x")
    with pytest.raises(EmbeddingError, match="no embeddings"):
        await LiteLlmEmbedder("m", embed_fn=empty).embed_query("x")


# ---- config -------------------------------------------------------------------------------------------------------------------


def test_config_builds_every_provider_and_passes_settings_down():
    cfg = EmbeddingConfig(
        provider="hash",
        model="x",
        dimensions=32,
        batch_size=7,
        normalize=False,
        query_prefix="q: ",
        document_prefix="d: ",
    )
    e = cfg.build()
    assert (e.batch_size, e.normalize, e.query_prefix, e.document_prefix) == (7, False, "q: ", "d: ")
    assert type(EmbeddingConfig(model="nomic-embed-text").build()).__name__ == "OllamaEmbedder"  # the default
    for name in ("sentence-transformers", "huggingface"):
        assert (
            type(EmbeddingConfig(provider=name, model="BAAI/bge-small-en-v1.5").build()).__name__
            == "SentenceTransformerEmbedder"
        )


def test_cloud_config_reads_the_key_from_the_environment_by_name(monkeypatch):
    monkeypatch.setenv("COHERE_API_KEY", "key-123")
    e = EmbeddingConfig(
        provider="litellm", model="cohere/embed-english-v3.0", api_key_env="COHERE_API_KEY"
    ).build()
    assert type(e).__name__ == "LiteLlmEmbedder" and e._api_key == "key-123"
    monkeypatch.delenv("COHERE_API_KEY")
    with pytest.raises(ConfigurationError, match="COHERE_API_KEY"):
        EmbeddingConfig(provider="litellm", model="m", api_key_env="COHERE_API_KEY").build()
    with pytest.raises(ConfigurationError, match="NAME"):
        EmbeddingConfig(provider="litellm", model="m", api_key_env="sk-pasted-the-key").build()


def test_unknown_provider_and_custom_registration():
    from agentforge.embeddings import register_embedder

    with pytest.raises(ConfigurationError, match="Unknown embedding provider 'nope'.*ollama"):
        EmbeddingConfig(provider="nope", model="m").build()

    @register_embedder("mine")
    def _mine(cfg):
        return HashEmbedder(8)

    assert EmbeddingConfig(provider="mine", model="m").build().model_name == "hash-bow-8"
    for bad in ({"dimensions": 0}, {"batch_size": 0}, {"timeout_sec": 0}, {"model": ""}):
        with pytest.raises(ValueError):
            EmbeddingConfig(**{"model": "m", **bad})
