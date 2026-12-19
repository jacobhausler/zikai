"""Provider presets: resolution + rerank absence, no network.

Every resolve runs against an EMPTY adapter dict so only the preset table
+ env can produce an adapter; any real HTTP would mean a wrong-side build.
"""
import pytest

from zikai.adapters import PROVIDER_PRESETS, Lexical, resolve_adapter, rerank
from zikai.config import Settings

LEXICAL = {"lexical": Lexical()}
S = Settings(decider="auto")

REMOTE_ROWS = [n for n, r in PROVIDER_PRESETS.items()
               if r[1].startswith("https://")]
LOCAL_ROWS = [n for n, r in PROVIDER_PRESETS.items()
              if r[1].startswith("http://127.") or r[1].startswith("http://localhost")]
ALIAS_ROWS = [n for n, r in PROVIDER_PRESETS.items() if not r[1]]


def test_preset_shape():
    for n, r in PROVIDER_PRESETS.items():
        assert len(r) == 4 and isinstance(r[3], tuple), n
        assert r[0], n


@pytest.mark.parametrize("name", sorted(ALIAS_ROWS))
def test_alias_rows_pick_configured_adapter(name):
    transport = PROVIDER_PRESETS[name][0]
    adapters = dict(LEXICAL, **{transport: "sentinel"})
    assert resolve_adapter(name, S, adapters) == "sentinel"


@pytest.mark.parametrize("name", sorted(ALIAS_ROWS))
def test_alias_row_unconfigured_falls_to_lexical(name):
    assert resolve_adapter(name, S, LEXICAL).name == "lexical"


@pytest.mark.parametrize("name", sorted(REMOTE_ROWS + LOCAL_ROWS))
def test_resolve_per_preset_no_network(name, monkeypatch):
    def no_net(*a, **k):
        raise AssertionError(f"network attempt: {a}")
    monkeypatch.setattr("zikai.adapters.httpx.post", no_net)
    for key in PROVIDER_PRESETS[name][3]:
        monkeypatch.delenv(key, raising=False)
    transport, _, model, envs = PROVIDER_PRESETS[name]
    key_env = [k for k in envs if k.endswith("_API_KEY")]
    buildable = (transport in ("openai_compat", "openai", "anthropic")
                 and PROVIDER_PRESETS[name][1] and model)
    remote = PROVIDER_PRESETS[name][1].startswith("https://")

    # Stage 1 — nothing configured: remote rows (and every class-less/gated
    # row) must fall to lexical, never dial the vendor. localhost rows may
    # build keyless by design (a local server needs no key; a dead one fails
    # fast per-node) — the no_net patch proves nothing dialled either way.
    assert resolve_adapter(name, S, LEXICAL).name == ("lexical" if (remote or not buildable) else name)

    # Stage 2 — configured (key env present): buildable rows resolve from
    # the preset defaults; the rest stay lexical even with a key handed them.
    if key_env:
        monkeypatch.setenv(key_env[0], "k-test")
    got = resolve_adapter(name, S, LEXICAL)
    if buildable:
        assert got.name == name
        assert got.model == PROVIDER_PRESETS[name][2]
        assert got.base_url == PROVIDER_PRESETS[name][1].rstrip("/")
    else:
        assert got.name == "lexical"


def test_classless_transports_never_route():
    # decisions/responses/rerank rows exist but have no adapter class yet:
    # they must resolve to lexical, never 500, never dial the vendor.
    for name in ("jev-typesafe", "perplexity-decisions", "openai-decisions",
                 "openai_responses", "cohere_rerank", "jina_rerank"):
        assert resolve_adapter(name, S, LEXICAL).name == "lexical"


def test_env_override_of_preset_defaults(monkeypatch):
    monkeypatch.setenv("LAYA_BASE_URL", "http://10.0.0.9:9/v1")
    monkeypatch.setenv("LAYA_MODEL", "custom-b24")
    monkeypatch.setenv("LAYA_API_KEY", "k-test")
    got = resolve_adapter("laya", S, LEXICAL)
    assert (got.base_url, got.model) == ("http://10.0.0.9:9/v1", "custom-b24")


def test_rerank_absent_by_default():
    # no env, no transport arg sense: both vendor rows return None untouched
    import os
    for k in ("CO_API_KEY", "JINA_API_KEY"):
        os.environ.pop(k, None)
    assert rerank("cohere_rerank", "q", ["a", "b"], 1.0) is None
    assert rerank("jina_rerank", "q", ["a", "b"], 1.0) is None
    assert rerank("openai", "q", ["a"], 1.0) is None          # not a reranker
    assert rerank("cohere_rerank", "q", [], 1.0) is None       # empty docs


def test_engine_rerank_off_by_default():
    from zikai.engine import Engine
    tree = {"root": {"options": [], "question": "", "cluster_options": [],
                     "clusters_ref": []}}
    e = Engine({"a": {"slug": "a", "hanzi": "一", "meaning": "one"}}, tree, S,
               dict(LEXICAL))
    sl = [("a", 0.5)]
    assert e._vendor_rerank("one", sl) is sl                   # untouched


# --- jev-native leg (Open-Jev lane, /v1/systemone) --------------------------

class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def _jev_settings(**kw):
    fields: dict = dict(decider="auto",
                        laya_base_url="http://127.0.0.1:9/v1",
                        laya_model="open-jev",
                        laya_transport="decisions_api")
    fields.update(kw)
    return Settings(**fields)


def test_laya_transport_decisions_api_builds_openjev_leg():
    from zikai.adapters import DecisionsAPI, build_adapters
    s = _jev_settings()
    adapters = build_adapters(s)
    assert "decisions_api" in adapters and "openai_compat" not in adapters
    got = adapters["decisions_api"]
    assert isinstance(got, DecisionsAPI) and got.name == "openjev"
    # auto order and both names reach the same adapter
    assert resolve_adapter(None, s, adapters) is got
    assert resolve_adapter("openjev", s, adapters) is got
    assert resolve_adapter("decisions_api", s, adapters) is got
    assert resolve_adapter("lexical", s, adapters).name == "lexical"


def test_laya_transport_default_stays_chat_completions():
    from zikai.adapters import OpenAICompat, build_adapters
    s = Settings(decider="auto", laya_base_url="http://127.0.0.1:9/v1",
                 laya_model="qwen38-next")
    adapters = build_adapters(s)
    assert isinstance(adapters["openai_compat"], OpenAICompat)
    assert "decisions_api" not in adapters


def test_decisions_api_default_path_stays_systemone():
    from zikai.adapters import DecisionsAPI, build_adapters
    built = build_adapters(_jev_settings())["decisions_api"]
    assert isinstance(built, DecisionsAPI) and built.path == "systemone"
    assert DecisionsAPI("http://127.0.0.1:9/v1", "", "m", 8.0).path == "systemone"


def test_decisions_api_laya_path_score_is_rollback_leg(monkeypatch):
    from zikai.adapters import build_adapters
    cap = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        cap.update(url=url, body=json)
        return _Resp({"answers": {"answer": {
            "type": "choice", "choice": "a",
            "probabilities": {"a": 0.7, "b": 0.3}}}})

    monkeypatch.setattr("zikai.adapters.httpx.post", fake_post)
    s = _jev_settings(laya_base_url="http://127.0.0.1:9/v1/",
                      laya_path="score")
    ad = build_adapters(s)["decisions_api"]
    assert ad.name == "laya"          # honest label: the rollback leg answered
    d = ad.decide("t", "q", [{"value": "a", "label": "A"},
                             {"value": "b", "label": "B"}])
    assert cap["url"] == "http://127.0.0.1:9/v1/score"
    assert cap["body"]["questions"]["answer"]["criteria"] == {"a": "A", "b": "B"}
    assert (d.value, d.confidence, d.error) == ("a", 0.7, None)


def test_decisions_api_request_shape_and_parse(monkeypatch):
    from zikai.adapters import DecisionsAPI
    cap = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        cap.update(url=url, body=json, timeout=timeout)
        return _Resp({"answers": {"answer": {
            "type": "choice", "choice": "b",
            "probabilities": {"a": 0.1, "b": 0.8, "c": 0.1},
            "confidence": 0.3}}, "model": "Qwen/Qwen3.5-9B"})

    monkeypatch.setattr("zikai.adapters.httpx.post", fake_post)
    ad = DecisionsAPI("http://127.0.0.1:9/v1/", "", "open-jev", 8.0,
                      name="openjev")
    opts = [{"value": "a", "label": "Follow procedures"},
            {"value": "b", "label": "Look before leaping"},
            {"value": "c", "label": "Strike while hot"}]
    d = ad.decide("state text", "Which single option fits?", opts)
    assert cap["url"] == "http://127.0.0.1:9/v1/systemone"
    assert cap["body"]["model"] == "open-jev"
    assert cap["body"]["state"] == "state text"
    q = cap["body"]["questions"]["answer"]
    assert q["type"] == "choice"
    assert q["instructions"] == "Which single option fits?"
    assert q["criteria"] == {"a": "Follow procedures",
                             "b": "Look before leaping",
                             "c": "Strike while hot"}
    assert (d.value, d.confidence, d.error, d.adapter) == ("b", 0.8, None, "openjev")


def test_decisions_api_transport_error_fails_open(monkeypatch):
    from zikai.adapters import DecisionsAPI

    def boom(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr("zikai.adapters.httpx.post", boom)
    d = DecisionsAPI("http://127.0.0.1:9/v1", "", "open-jev", 8.0).decide(
        "t", "q", [{"value": "a", "label": "A"}])
    assert d.value is None and d.error and "OSError" in d.error


def test_decisions_api_http_error_fails_open(monkeypatch):
    from zikai.adapters import DecisionsAPI
    monkeypatch.setattr("zikai.adapters.httpx.post",
                        lambda *a, **k: _Resp({"error": "bad"}, 422))
    d = DecisionsAPI("http://127.0.0.1:9/v1", "", "open-jev", 8.0).decide(
        "t", "q", [{"value": "a", "label": "A"}])
    assert d.value is None and d.error and "422" in d.error


def test_decisions_api_off_list_choice_is_error(monkeypatch):
    from zikai.adapters import DecisionsAPI
    monkeypatch.setattr("zikai.adapters.httpx.post", lambda *a, **k: _Resp(
        {"answers": {"answer": {"type": "choice", "choice": "zzz",
                                "probabilities": {"zzz": 1.0}}}}))
    d = DecisionsAPI("http://127.0.0.1:9/v1", "", "open-jev", 8.0).decide(
        "t", "q", [{"value": "a", "label": "A"}])
    assert d.value is None and "not in options" in d.error
