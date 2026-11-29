import pytest

from common import llm


def test_default_provider_is_openai(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("OPENAI_MODEL", "some-model")
    assert llm.resolve().provider == "openai"


def test_per_agent_override(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("ANALYST_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OPENAI_MODEL", "some-model")
    assert llm.resolve("analyst").provider == "ollama"
    assert llm.resolve("commander").provider == "openai"


def test_unknown_provider_rejected(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bogus")
    with pytest.raises(ValueError):
        llm.resolve()


def test_missing_model_is_explicit(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_MODEL"):
        llm.resolve()


def test_every_model_client_is_bounded(monkeypatch):
    """P6: one qwen3 call ran 29 minutes and wedged the Commander; Ollama silently cut prompts to its
    default 4096-token window. Every client now has a timeout, and Ollama an explicit window + cap."""
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    m = llm.langchain_chat_model("commander")
    assert m.num_ctx >= 16384 and m.num_predict and m.client_kwargs["timeout"] == llm.LLM_TIMEOUT_S
    adk = llm.adk_model("analyst")
    assert adk._additional_args["num_ctx"] >= 16384 and adk._additional_args["timeout"] == llm.LLM_TIMEOUT_S
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "some-model")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real-000000000000")
    assert llm.langchain_chat_model("commander").request_timeout == llm.LLM_TIMEOUT_S
    assert llm.adk_model("analyst")._additional_args["timeout"] == llm.LLM_TIMEOUT_S
