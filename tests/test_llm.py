from types import SimpleNamespace

import pytest

import app.llm as llm_module
from app.llm import LLMClient


@pytest.mark.asyncio
async def test_openrouter_request_uses_configured_model_and_bearer_key(monkeypatch):
    settings = SimpleNamespace(
        llm_enabled=True,
        llm_api_key="test-key",
        llm_base_url="https://openrouter.ai/api/v1/",
        llm_model="google/gemma-4-26b-a4b-it:free",
    )
    monkeypatch.setattr(llm_module, "settings", settings)
    calls = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Проверено."}}]}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, *, headers, json):
            calls.update(url=url, headers=headers, body=json)
            return Response()

    monkeypatch.setattr(llm_module.httpx, "AsyncClient", lambda timeout: Client())

    response = await LLMClient().chat("system", "user")

    assert response == "Проверено."
    assert calls["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert calls["headers"]["Authorization"] == "Bearer test-key"
    assert calls["body"]["model"] == "google/gemma-4-26b-a4b-it:free"
    assert "response_format" not in calls["body"]
    settings.llm_api_key = " Bearer test-key\n"
    await LLMClient().chat("system", "user", json_object=True)
    assert calls["headers"]["Authorization"] == "Bearer test-key"
    assert calls["body"]["response_format"] == {"type": "json_object"}
    assert calls["body"]["models"] == [settings.llm_model, "google/gemma-4-31b-it:free", "openrouter/free"]
    assert "model" not in calls["body"]
    settings.llm_base_url = "https://other.example/v1"
    await LLMClient().chat("system", "user", json_object=True)
    assert calls["body"]["model"] == settings.llm_model
    assert "models" not in calls["body"]


@pytest.mark.asyncio
async def test_openrouter_request_rejects_missing_api_key(monkeypatch):
    monkeypatch.setattr(
        llm_module,
        "settings",
        SimpleNamespace(llm_enabled=True, llm_api_key="", llm_base_url="", llm_model=""),
    )

    with pytest.raises(ValueError, match="LLM_API_KEY is not configured"):
        await LLMClient().chat("system", "user")
