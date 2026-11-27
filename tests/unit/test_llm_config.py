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
