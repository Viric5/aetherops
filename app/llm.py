import httpx
from app.config import settings

class LLMClient:
    """Optional OpenAI-compatible adapter. MVP does not require an LLM."""
    async def chat(self, system: str, user: str) -> str:
        if not settings.llm_enabled:
            return "LLM disabled; deterministic policy used."
        if not settings.llm_api_key.strip():
            raise ValueError("LLM_API_KEY is not configured")
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                json={
                    "model": settings.llm_model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "temperature": 0,
                },
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]

llm = LLMClient()
