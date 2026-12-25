from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """All knobs via env (prefix ZIKAI_) or .env — never required at import."""

    model_config = SettingsConfigDict(env_prefix="ZIKAI_", env_file=".env",
                                      extra="ignore")

    # --- corpus -----------------------------------------------------
    corpus_path: str = str(REPO_ROOT / "data" / "corpus.json")
    tree_path: str = str(REPO_ROOT / "data" / "decision_tree.json")

    # --- service ----------------------------------------------------
    # ONE key source: newline file (0600). Keys present = enforced;
    # unset/empty/unreadable = open (that IS the local-dev and the
    # fail-open state — no second flag to fall out of sync).
    api_keys_file: str = ""
    dashboard: bool = True

    # --- decider (laya-compatible OpenAI endpoint is the default) --
    # decider="openai" | "anthropic" | "openai_compat" | "lexical"
    decider: str = "auto"        # auto = first configured remote, else lexical
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_model: str = "claude-3-5-haiku-latest"
    # generic openai-compatible (laya / sglang / vllm / together / fireworks / groq)
    laya_base_url: str = ""      # e.g. http://192.168.0.122:18030/v1
    laya_api_key: str = ""       # generic bearer key for the compat endpoint
    laya_model: str = "qwen38-next"
    # Wire protocol of the laya leg: ""/"openai_compat" = /chat/completions
    # (laya lane, sglang); "decisions_api" = jev-native decision POST
    # (Open-Jev lane on rhuidean:18034, which does NOT serve chat).
    laya_transport: str = ""
    # Path suffix of the jev-native POST: "systemone" = Open-Jev lane
    # (/v1/systemone); "score" = laya lane (/v1/score, same wire shape —
    # the rollback target, served hot on rhuidean:18032).
    laya_path: str = "systemone"
    decision_timeout_s: float = 20.0
    # /decide marks no_fit below this calibrated confidence (see
    # engine._calibrate); 0 disables the flag.
    no_fit_floor: float = 0.25
    # optional vendor rerank stage: "cohere_rerank" | "jina_rerank" (must
    # match a PROVIDER_PRESETS rerank row whose key env must also be set);
    # "" = off. Fail-open: a rerank miss never changes behaviour.
    rerank_transport: str = ""

    @property
    def key_set(self) -> set[str]:
        """Read FRESH on every auth check — key rotation = file edit,
        no restart. Unreadable file = no keys = open, never a crash."""
        if not self.api_keys_file:
            return set()
        try:
            p = Path(self.api_keys_file)
            return {ln.strip() for ln in p.read_text().splitlines()
                    if ln.strip() and not ln.startswith("#")}
        except OSError:
            return set()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
