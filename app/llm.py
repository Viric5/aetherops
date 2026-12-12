import httpx
from app.config import settings

class LLMClient:
    """Optional OpenAI-compatible adapter. MVP does not require an LLM."""
    async def chat(self, system: str, user: str, *, json_object: bool = False) -> str:
        if not settings.llm_enabled:
            return "LLM disabled; deterministic policy used."
        key = settings.llm_api_key.strip().removeprefix("Bearer ").strip()
        if not key:
            raise ValueError("LLM_API_KEY is not configured")
        base = settings.llm_base_url.strip().rstrip("/")
        model = settings.llm_model.strip()
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
        }
        if json_object and base == "https://openrouter.ai/api/v1" and model == "google/gemma-4-26b-a4b-it:free":
            payload["response_format"] = {"type": "json_object"}
        async with httpx.AsyncClient(timeout=25 if json_object else 10) as client:
            response = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]

llm = LLMClient()
