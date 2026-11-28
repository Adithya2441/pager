"""LLM provider switch shared by the Commander (LangGraph) and the Analyst (Google ADK).

One env var (LLM_PROVIDER, or a per-agent override such as ANALYST_LLM_PROVIDER) picks the
backend. Both frameworks get the same model so eval runs compare providers, not frameworks.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

Provider = Literal["openai", "ollama", "nim", "gemini"]
PROVIDERS: tuple[Provider, ...] = ("openai", "ollama", "nim", "gemini")

NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"

# Found in P6: one qwen3 call ran for 29 minutes and wedged the Commander for every later alert.
# LLM_TIMEOUT_S is the HTTP client timeout, which bounds a provider that hangs. It is NOT a bound on
# total call time when the answer is streamed (ChatOllama always streams; ADK may): each chunk resets
# it, so it only bounds silence between tokens. What bounds a local model that keeps generating is
# OLLAMA_NUM_PREDICT (a cap on answer length). The clients never retry on their own (max_retries=0,
# num_retries=0): the Commander's retry budget lives in one place, commander/llm_calls.LLM_ATTEMPTS.
LLM_TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "300"))
# Ollama's default context window is 4096 tokens and it truncates longer prompts silently. Pager's
# largest prompts are ~11.5k tokens (hypothesize, the Analyst), so 16384 leaves room for the answer.
OLLAMA_NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
OLLAMA_NUM_PREDICT = int(os.environ.get("OLLAMA_NUM_PREDICT", "4096"))  # hard cap on one answer


@dataclass(frozen=True)
class LLMConfig:
    provider: Provider
    model: str
    base_url: str | None
    api_key_env: str | None


def resolve(agent: str | None = None) -> LLMConfig:
    """Return the config for an agent ("commander", "analyst", ...) or the global default."""
    provider = None
    if agent:
        provider = os.getenv(f"{agent.upper()}_LLM_PROVIDER")
    provider = (provider or os.getenv("LLM_PROVIDER", "openai")).lower()
    if provider not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER must be one of {PROVIDERS}, got {provider!r}")

    if provider == "openai":
        return LLMConfig("openai", _need("OPENAI_MODEL"), None, "OPENAI_API_KEY")
    if provider == "ollama":
        base = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        return LLMConfig("ollama", os.getenv("OLLAMA_MODEL", "qwen3:14b"), base, None)
    if provider == "nim":
        return LLMConfig("nim", _need("NIM_MODEL"), NIM_BASE_URL, "NVIDIA_API_KEY")
    return LLMConfig("gemini", _need("GEMINI_MODEL"), None, "GOOGLE_API_KEY")


def langchain_chat_model(agent: str | None = None, temperature: float | None = None):
    """Chat model for LangGraph nodes.

    temperature is only sent when given: OpenAI reasoning models (gpt-6-*) reject it.
    """
    cfg = resolve(agent)
    extra = {} if temperature is None else {"temperature": temperature}
    if cfg.provider == "ollama":
        from langchain_ollama import ChatOllama

        # reasoning=False keeps qwen3 <think> text out of answers and A2A artifacts.
        return ChatOllama(
            model=cfg.model,
            base_url=cfg.base_url,
            reasoning=False,
            num_ctx=OLLAMA_NUM_CTX,
            num_predict=OLLAMA_NUM_PREDICT,
            client_kwargs={"timeout": LLM_TIMEOUT_S},
            **extra,
        )

    from langchain_openai import ChatOpenAI

    base = cfg.base_url
    if cfg.provider == "gemini":
        # Gemini's OpenAI-compatible endpoint keeps one client code path.
        base = "https://generativelanguage.googleapis.com/v1beta/openai/"
    return ChatOpenAI(
        model=cfg.model, base_url=base, api_key=_key(cfg), timeout=LLM_TIMEOUT_S, max_retries=0, **extra
    )


def adk_model(agent: str | None = "analyst"):
    """Model object for a Google ADK LlmAgent."""
    cfg = resolve(agent)
    if cfg.provider == "gemini":
        from google.adk.models.google_llm import Gemini
        from google.genai import types

        os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "FALSE")
        # ADK talks to Gemini natively. Its client takes the same HTTP timeout (in ms) through
        # http_options; ADK only retries when retry_options is set, and it is left unset.
        timeout = types.HttpOptions(timeout=int(LLM_TIMEOUT_S * 1000))
        return Gemini(model=cfg.model, client_kwargs={"http_options": timeout})

    from google.adk.models.lite_llm import LiteLlm

    bounded = {"timeout": LLM_TIMEOUT_S, "num_retries": 0}
    if cfg.provider == "openai":
        return LiteLlm(model=f"openai/{cfg.model}", api_key=_key(cfg), **bounded)
    if cfg.provider == "ollama":
        # ollama_chat/ supports tool calling; plain ollama/ does not. num_ctx/num_predict as above.
        return LiteLlm(
            model=f"ollama_chat/{cfg.model}",
            api_base=cfg.base_url,
            num_ctx=OLLAMA_NUM_CTX,
            num_predict=OLLAMA_NUM_PREDICT,
            **bounded,
        )
    return LiteLlm(model=f"openai/{cfg.model}", api_base=cfg.base_url, api_key=_key(cfg), **bounded)


def _need(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is not set (see .env.example)")
    return value


def _key(cfg: LLMConfig) -> str:
    assert cfg.api_key_env
    return _need(cfg.api_key_env)
